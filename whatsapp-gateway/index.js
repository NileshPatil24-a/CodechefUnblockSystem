const fs = require('fs');
const path = require('path');
const express = require('express');
const cors = require('cors');
const QRCode = require('qrcode');
const qrcodeTerminal = require('qrcode-terminal');
const { Client, LocalAuth } = require('whatsapp-web.js');

const PORT = Number(process.env.GATEWAY_PORT || 3001);
const BACKEND_URL = (process.env.BACKEND_URL || 'http://127.0.0.1:8000').replace(/\/$/, '');

const app = express();
app.use(cors());
app.use(express.json());

/**
 * Per-operator WhatsApp session registry and startup mutex.
 * Each support engineer gets an isolated LocalAuth clientId so their own WhatsApp stays paired.
 */
const sessions = new Map();
const startingPromises = new Map();

function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
}

function getSessionDir(operatorKey) {
    return path.join(__dirname, '.wwebjs_auth', `session-${operatorKey}`);
}

function hasSavedSession(operatorKey) {
    return fs.existsSync(getSessionDir(operatorKey));
}

function safeRemoveSessionDir(operatorKey) {
    const sessionDir = getSessionDir(operatorKey);
    if (!fs.existsSync(sessionDir)) return;
    try {
        fs.rmSync(sessionDir, { recursive: true, force: true, maxRetries: 6, retryDelay: 300 });
    } catch (err) {
        console.warn(`[${operatorKey}] Could not remove session dir immediately:`, err?.message || err);
    }
}

function getPublicSessionState(operatorKey) {
    const saved = hasSavedSession(operatorKey);
    const s = sessions.get(operatorKey);
    if (!s) {
        return {
            operator_key: operatorKey,
            status: 'disconnected',
            phone_number: '',
            qr_data_url: null,
            has_saved_session: saved,
            last_error: '',
            updated_at: null,
        };
    }
    const hideQr = s.status === 'ready' || s.status === 'authenticated';
    return {
        operator_key: operatorKey,
        status: s.status,
        phone_number: s.phoneNumber || '',
        qr_data_url: hideQr ? null : (s.qrDataUrl || null),
        has_saved_session: saved,
        last_error: s.lastError || '',
        updated_at: s.updatedAt,
    };
}

async function notifyBackendSessionEvent(operatorKey, status, phoneNumber = '') {
    try {
        await fetch(`${BACKEND_URL}/api/whatsapp/session-event`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                operator_key: operatorKey,
                status,
                phone_number: phoneNumber,
            }),
        });
    } catch (_) {
        // Backend may not be up yet during startup; ignore transient failure
    }
}

async function startOperatorSession(operatorKey) {
    if (startingPromises.has(operatorKey)) {
        return startingPromises.get(operatorKey);
    }

    const startTask = _startOperatorSessionImpl(operatorKey).finally(() => {
        startingPromises.delete(operatorKey);
    });
    startingPromises.set(operatorKey, startTask);
    return startTask;
}

async function _startOperatorSessionImpl(operatorKey) {
    const existing = sessions.get(operatorKey);
    if (existing && ['initializing', 'qr_ready', 'authenticated', 'ready'].includes(existing.status)) {
        return getPublicSessionState(operatorKey);
    }
    if (existing) {
        try {
            await existing.client.destroy();
        } catch (_) {
            // ignore cleanup errors on stale client
        }
        sessions.delete(operatorKey);
        await sleep(400);
    }

    const client = new Client({
        authStrategy: new LocalAuth({ clientId: operatorKey, rmMaxRetries: 6 }),
        authTimeoutMs: 120000,
        qrMaxRetries: 5,
        puppeteer: {
            headless: process.env.WA_HEADLESS !== 'false',
            protocolTimeout: 180000,
            args: [
                '--no-sandbox',
                '--disable-setuid-sandbox',
                '--disable-dev-shm-usage',
                '--disable-gpu',
            ],
        },
    });

    const record = {
        operatorKey,
        client,
        status: 'initializing',
        phoneNumber: '',
        qrDataUrl: null,
        lastError: '',
        updatedAt: new Date().toISOString(),
    };
    sessions.set(operatorKey, record);
    await notifyBackendSessionEvent(operatorKey, 'initializing');

    client.on('loading_screen', (percent, message) => {
        console.log(`[${operatorKey}] Loading WhatsApp Web: ${percent}% (${message})`);
    });

    client.on('qr', async (qr) => {
        try {
            record.status = 'qr_ready';
            record.qrDataUrl = await QRCode.toDataURL(qr);
            record.lastError = '';
            record.updatedAt = new Date().toISOString();
            console.log(`\n[${operatorKey}] Scan WhatsApp QR code in Dashboard or terminal:`);
            qrcodeTerminal.generate(qr, { small: true });
            await notifyBackendSessionEvent(operatorKey, 'qr_ready');
        } catch (err) {
            record.lastError = String(err);
        }
    });

    client.on('authenticated', async () => {
        record.status = 'authenticated';
        record.qrDataUrl = null;
        record.lastError = '';
        record.updatedAt = new Date().toISOString();
        console.log(`[${operatorKey}] WhatsApp authenticated.`);
        await notifyBackendSessionEvent(operatorKey, 'authenticated');
    });

    client.on('ready', async () => {
        const wid = client.info?.wid?.user || '';
        record.status = 'ready';
        record.phoneNumber = wid;
        record.qrDataUrl = null;
        record.lastError = '';
        record.updatedAt = new Date().toISOString();
        console.log(`[${operatorKey}] WhatsApp ready (number: ${wid || 'unknown'}).`);
        await notifyBackendSessionEvent(operatorKey, 'ready', wid);
    });

    client.on('auth_failure', async (msg) => {
        record.status = 'error';
        record.lastError = `Auth failure: ${msg}`;
        record.updatedAt = new Date().toISOString();
        console.error(`[${operatorKey}] Auth failure:`, msg);
        await notifyBackendSessionEvent(operatorKey, 'error');
    });

    client.on('disconnected', async (reason) => {
        record.status = 'disconnected';
        record.qrDataUrl = null;
        record.lastError = String(reason || '');
        record.updatedAt = new Date().toISOString();
        console.log(`[${operatorKey}] Disconnected:`, reason);
        await notifyBackendSessionEvent(operatorKey, 'disconnected');

        if (String(reason).toUpperCase() === 'LOGOUT') {
            try {
                await record.client.destroy();
            } catch (_) {
                // ignore destroy errors
            }
            sessions.delete(operatorKey);
            await sleep(500);
            safeRemoveSessionDir(operatorKey);
        }
    });

    client.on('message', async (msg) => {
        try {
            if (msg.fromMe) return;

            const chat = await msg.getChat();
            if (!chat.isGroup) return;

            const contact = await msg.getContact();
            const senderName = contact?.pushname || contact?.name || msg.author || msg.from;

            let imageBase64 = '';
            let imageMimeType = '';
            if (msg.hasMedia) {
                try {
                    const media = await msg.downloadMedia();
                    if (media && media.data && media.mimetype && media.mimetype.startsWith('image/')) {
                        imageBase64 = media.data;
                        imageMimeType = media.mimetype;
                    }
                } catch (mediaErr) {
                    console.warn(`[${operatorKey}] Failed to download media:`, mediaErr?.message || mediaErr);
                }
            }

            if (!msg.body && !imageBase64) return;

            const payload = {
                operator_key: operatorKey,
                message: msg.body || '',
                sender: msg.author || msg.from,
                sender_name: senderName,
                is_group: true,
                group_name: chat.name || '',
                group_id: msg.from,
                message_id: msg.id?._serialized || '',
                image_base64: imageBase64,
                image_mimetype: imageMimeType,
            };

            const response = await fetch(`${BACKEND_URL}/api/whatsapp/incoming`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });

            if (!response.ok) {
                console.error(`[${operatorKey}] Backend returned HTTP ${response.status}`);
            }
        } catch (error) {
            console.error(`[${operatorKey}] Error handling message:`, error);
        }
    });

    client.initialize().catch(async (err) => {
        record.status = 'error';
        record.lastError = String(err);
        record.updatedAt = new Date().toISOString();
        console.error(`[${operatorKey}] Initialization error:`, err);
        await notifyBackendSessionEvent(operatorKey, 'error');
    });

    return getPublicSessionState(operatorKey);
}

async function stopOperatorSession(operatorKey, logout = false) {
    const record = sessions.get(operatorKey);
    if (record) {
        try {
            if (logout && record.status === 'ready') {
                await record.client.logout();
            }
        } catch (_) {
            // Ignore logout errors when already disconnected
        }
        try {
            await record.client.destroy();
        } catch (_) {
            // Ignore destroy errors
        }
        sessions.delete(operatorKey);
    }

    if (logout) {
        await sleep(500);
        safeRemoveSessionDir(operatorKey);
    }
    await notifyBackendSessionEvent(operatorKey, 'disconnected');
    return getPublicSessionState(operatorKey);
}

app.get('/health', (_req, res) => {
    res.json({
        status: 'ok',
        active_sessions: Array.from(sessions.keys()),
        backend_url: BACKEND_URL,
    });
});

app.get('/sessions', (_req, res) => {
    const list = Array.from(sessions.keys()).map((key) => getPublicSessionState(key));
    res.json({ sessions: list });
});

app.get('/sessions/:operatorKey', (req, res) => {
    res.json(getPublicSessionState(req.params.operatorKey));
});

app.post('/sessions/:operatorKey/start', async (req, res) => {
    try {
        const state = await startOperatorSession(req.params.operatorKey);
        res.json(state);
    } catch (err) {
        res.status(500).json({ error: String(err) });
    }
});

app.post('/sessions/:operatorKey/stop', async (req, res) => {
    try {
        const logout = Boolean(req.body?.logout);
        const state = await stopOperatorSession(req.params.operatorKey, logout);
        res.json(state);
    } catch (err) {
        res.status(500).json({ error: String(err) });
    }
});

app.get('/sessions/:operatorKey/groups', async (req, res) => {
    const record = sessions.get(req.params.operatorKey);
    if (!record || record.status !== 'ready') {
        return res.status(409).json({
            error: `Operator session '${req.params.operatorKey}' is not ready (status: ${record?.status || 'disconnected'}).`,
        });
    }
    try {
        const chats = await record.client.getChats();
        const groups = chats
            .filter((chat) => chat.isGroup)
            .map((chat) => ({
                group_jid: chat.id?._serialized || '',
                group_name: chat.name || 'Unnamed Group',
                participants_count: Array.isArray(chat.participants) ? chat.participants.length : 0,
            }));
        res.json({ groups });
    } catch (err) {
        res.status(500).json({ error: String(err) });
    }
});

app.post('/sessions/:operatorKey/send', async (req, res) => {
    const record = sessions.get(req.params.operatorKey);
    if (!record || record.status !== 'ready') {
        return res.status(409).json({
            error: `Operator session '${req.params.operatorKey}' is not ready.`,
        });
    }
    const { chat_id, text, quoted_message_id } = req.body || {};
    if (!chat_id || !text) {
        return res.status(400).json({ error: 'chat_id and text are required.' });
    }
    try {
        const sendOptions = { sendSeen: false };
        if (quoted_message_id && !String(quoted_message_id).startsWith('sim-')) {
            sendOptions.quotedMessageId = quoted_message_id;
        }
        let sent;
        try {
            sent = await record.client.sendMessage(chat_id, text, sendOptions);
        } catch (firstErr) {
            if (sendOptions.quotedMessageId) {
                delete sendOptions.quotedMessageId;
                sent = await record.client.sendMessage(chat_id, text, sendOptions);
            } else {
                throw firstErr;
            }
        }
        res.json({
            sent: true,
            message_id: sent?.id?._serialized || '',
        });
    } catch (err) {
        console.error(`[${req.params.operatorKey}] /send error for ${chat_id}:`, err);
        res.status(500).json({ error: err?.message || String(err) });
    }
});

async function fetchRegisteredOperatorKeys() {
    for (let attempt = 0; attempt < 3; attempt++) {
        try {
            const resp = await fetch(`${BACKEND_URL}/api/whatsapp/registered-keys`);
            if (resp.ok) {
                const data = await resp.json();
                if (Array.isArray(data.operator_keys)) {
                    return new Set(data.operator_keys);
                }
            }
        } catch (_) {
            // Backend may still be starting
        }
        await sleep(1000);
    }
    return null;
}

async function resumePairedSessions() {
    const authDir = path.join(__dirname, '.wwebjs_auth');
    if (!fs.existsSync(authDir)) return;
    try {
        const registeredKeys = await fetchRegisteredOperatorKeys();
        const entries = fs.readdirSync(authDir, { withFileTypes: true });
        for (const entry of entries) {
            if (entry.isDirectory() && entry.name.startsWith('session-')) {
                const operatorKey = entry.name.slice('session-'.length);
                if (!operatorKey) continue;
                if (registeredKeys && !registeredKeys.has(operatorKey)) {
                    console.log(`[${operatorKey}] Skipping unregistered leftover session folder.`);
                    continue;
                }
                console.log(`[${operatorKey}] Auto-resuming saved WhatsApp session...`);
                try {
                    await startOperatorSession(operatorKey);
                } catch (err) {
                    console.error(`[${operatorKey}] Auto-resume failed:`, err);
                }
                await sleep(1500);
            }
        }
    } catch (err) {
        console.error('Could not scan .wwebjs_auth for saved sessions:', err);
    }
}

process.on('unhandledRejection', async (reason) => {
    const msg = String(reason || '');
    console.error('[Gateway] Caught unhandled promise rejection (kept server alive):', reason);

    if (msg.includes('EBUSY') && msg.includes('session-')) {
        const match = msg.match(/session-([A-Za-z0-9_-]+)/);
        if (match) {
            const key = match[1];
            const rec = sessions.get(key);
            if (rec) {
                try {
                    await rec.client.destroy();
                } catch (_) {
                    // ignore
                }
                sessions.delete(key);
            }
            await sleep(500);
            safeRemoveSessionDir(key);
            await notifyBackendSessionEvent(key, 'disconnected');
        }
        return;
    }

    if (msg.includes('auth timeout')) {
        for (const [key, rec] of sessions.entries()) {
            if (rec.status === 'initializing') {
                rec.status = 'error';
                rec.lastError = 'WhatsApp Web timed out loading (auth timeout). Click Connect to retry.';
                rec.updatedAt = new Date().toISOString();
                notifyBackendSessionEvent(key, 'error');
            }
        }
    }
});

app.listen(PORT, () => {
    console.log(`Multi-Operator WhatsApp Gateway listening on http://127.0.0.1:${PORT}`);
    console.log(`Forwarding group messages to ${BACKEND_URL}/api/whatsapp/incoming`);
    resumePairedSessions();
});
