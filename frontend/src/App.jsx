import React, { useEffect, useState } from 'react';
import { api, getToken, setToken } from './api';

export default function App() {
  const [mode, setMode] = useState('login'); // 'login' | 'register'
  const [mobileNumber, setMobileNumber] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [user, setUser] = useState(null);
  const [checkingSession, setCheckingSession] = useState(Boolean(getToken()));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [waState, setWaState] = useState(null);
  const [waBusy, setWaBusy] = useState(false);
  const [waLoading, setWaLoading] = useState(false);

  const [waGroups, setWaGroups] = useState([]);
  const [savedGroups, setSavedGroups] = useState([]);
  const [groupSearch, setGroupSearch] = useState('');
  const [groupsLoading, setGroupsLoading] = useState(false);
  const [groupsSaving, setGroupsSaving] = useState(false);
  const [groupsMsg, setGroupsMsg] = useState('');
  const [groupsErr, setGroupsErr] = useState('');
  const [groupsVisible, setGroupsVisible] = useState(true);

  const [contestText, setContestText] = useState('');
  const [savedContestCodes, setSavedContestCodes] = useState([]);
  const [contestSaving, setContestSaving] = useState(false);
  const [contestMsg, setContestMsg] = useState('');
  const [contestErr, setContestErr] = useState('');

  const [ccState, setCcState] = useState(null);
  const [ccUsername, setCcUsername] = useState('');
  const [ccPassword, setCcPassword] = useState('');
  const [ccBusy, setCcBusy] = useState(false);
  const [ccMsg, setCcMsg] = useState('');
  const [ccErr, setCcErr] = useState('');

  const [testCode, setTestCode] = useState('MITJAVA01');
  const [testUser, setTestUser] = useState('');
  const [testBusy, setTestBusy] = useState(false);
  const [testResult, setTestResult] = useState(null);
  const [testErr, setTestErr] = useState('');

  useEffect(() => {
    const token = getToken();
    if (!token) {
      setCheckingSession(false);
      return;
    }
    api
      .me()
      .then((u) => setUser(u))
      .catch(() => setToken(''))
      .finally(() => setCheckingSession(false));
  }, []);

  useEffect(() => {
    if (!user) return undefined;
    let active = true;
    setWaLoading(true);

    api
      .whatsappStatus()
      .then((st) => {
        if (active) setWaState(st);
      })
      .catch(() => {})
      .finally(() => {
        if (active) setWaLoading(false);
      });

    api
      .codechefStatus()
      .then((st) => {
        if (active) {
          setCcState(st);
          if (st.codechef_username) setCcUsername(st.codechef_username);
        }
      })
      .catch(() => {});

    api
      .listSelectedWhatsAppGroups()
      .then((res) => {
        if (active) setSavedGroups(res.selected_groups || []);
      })
      .catch(() => {});

    api
      .getContestCodes()
      .then((res) => {
        if (active) {
          setContestText(res.raw_text || '');
          setSavedContestCodes(res.contest_codes || []);
        }
      })
      .catch(() => {});

    return () => {
      active = false;
    };
  }, [user]);

  useEffect(() => {
    if (!user || !waState) return undefined;
    const transient = ['initializing', 'qr_ready', 'authenticated'].includes(waState.status);
    if (!transient) return undefined;

    const timer = setInterval(async () => {
      try {
        const st = await api.whatsappStatus();
        setWaState(st);
      } catch (_) {
        // ignore transient poll error
      }
    }, 2500);

    return () => clearInterval(timer);
  }, [user, waState]);

  useEffect(() => {
    if (!user || waState?.status !== 'ready') return;
    if (waGroups.length > 0 || groupsLoading) return;
    handleLoadGroups(true);
  }, [user, waState?.status]);

  async function handleLoadGroups(silent = false) {
    if (!silent) {
      setGroupsErr('');
      setGroupsMsg('');
    }
    setGroupsLoading(true);
    try {
      const res = await api.listWhatsAppGroups();
      setWaGroups(res.groups || []);
      const selected = (res.groups || [])
        .filter((g) => g.is_selected)
        .map((g) => ({ group_jid: g.group_jid, group_name: g.group_name }));
      setSavedGroups(selected);
    } catch (err) {
      if (!silent) setGroupsErr(err.message);
    } finally {
      setGroupsLoading(false);
    }
  }

  function toggleGroupSelection(groupJid) {
    setGroupsMsg('');
    setWaGroups((prev) =>
      prev.map((g) =>
        g.group_jid === groupJid ? { ...g, is_selected: !g.is_selected } : g
      )
    );
  }

  function setAllGroupsSelected(selectedFlag) {
    setGroupsMsg('');
    const q = groupSearch.trim().toLowerCase();
    setWaGroups((prev) =>
      prev.map((g) => {
        if (!q || g.group_name.toLowerCase().includes(q)) {
          return { ...g, is_selected: selectedFlag };
        }
        return g;
      })
    );
  }

  async function handleSaveGroups() {
    setGroupsErr('');
    setGroupsMsg('');
    setGroupsSaving(true);
    try {
      const selected = waGroups
        .filter((g) => g.is_selected)
        .map((g) => ({ group_jid: g.group_jid, group_name: g.group_name }));
      const res = await api.saveWhatsAppGroups(selected);
      setSavedGroups(res.selected_groups || []);
      setGroupsMsg(`Saved access for ${res.saved_count} WhatsApp group(s).`);
    } catch (err) {
      setGroupsErr(err.message);
    } finally {
      setGroupsSaving(false);
    }
  }

  async function handleSaveContestCodes(e) {
    e.preventDefault();
    setContestErr('');
    setContestMsg('');
    setContestSaving(true);
    try {
      const res = await api.saveContestCodes(contestText);
      setContestText(res.raw_text || '');
      setSavedContestCodes(res.contest_codes || []);
      setContestMsg(`Saved ${res.saved_count} contest code(s) for today.`);
    } catch (err) {
      setContestErr(err.message);
    } finally {
      setContestSaving(false);
    }
  }

  async function handleConnectWhatsApp() {
    setError('');
    setWaBusy(true);
    try {
      const st = await api.connectWhatsApp();
      setWaState(st);
    } catch (err) {
      setError(err.message);
    } finally {
      setWaBusy(false);
    }
  }

  async function handleRefreshWhatsApp() {
    setError('');
    try {
      const st = await api.whatsappStatus();
      setWaState(st);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleDisconnectWhatsApp(logout = false) {
    setError('');
    setWaBusy(true);
    try {
      const st = await api.disconnectWhatsApp(logout);
      setWaState(st);
    } catch (err) {
      setError(err.message);
    } finally {
      setWaBusy(false);
    }
  }

  async function handleSubmit(e) {
    e.preventDefault();
    setError('');

    if (mode === 'register' && password !== confirmPassword) {
      setError('Passwords do not match.');
      return;
    }

    setBusy(true);
    try {
      const res =
        mode === 'register'
          ? await api.register(mobileNumber, password)
          : await api.login(mobileNumber, password);
      setToken(res.access_token);
      setUser(res.user);
      setPassword('');
      setConfirmPassword('');
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleConnectCodeChef(e) {
    e.preventDefault();
    setCcErr('');
    setCcMsg('');
    setCcBusy(true);
    try {
      const st = await api.connectCodeChef(ccUsername, ccPassword);
      setCcState(st);
      setCcPassword('');
      setCcMsg(st.message || 'CodeChef login connected.');
    } catch (err) {
      setCcErr(err.message);
    } finally {
      setCcBusy(false);
    }
  }

  async function handleVerifyCodeChef() {
    setCcErr('');
    setCcMsg('');
    setCcBusy(true);
    try {
      const st = await api.verifyCodeChef();
      setCcState(st);
      setCcMsg(st.message || 'CodeChef session verified.');
    } catch (err) {
      setCcErr(err.message);
    } finally {
      setCcBusy(false);
    }
  }

  async function handleOpenCodeChefBrowser() {
    setCcErr('');
    setCcMsg('');
    try {
      const res = await api.openCodeChefBrowser();
      setCcMsg(res.message);
    } catch (err) {
      setCcErr(err.message);
    }
  }

  async function handleDisconnectCodeChef() {
    setCcErr('');
    setCcMsg('');
    setCcBusy(true);
    try {
      const st = await api.disconnectCodeChef();
      setCcState(st);
      setCcUsername('');
      setCcPassword('');
      setCcMsg(st.message || 'Disconnected CodeChef.');
    } catch (err) {
      setCcErr(err.message);
    } finally {
      setCcBusy(false);
    }
  }

  async function handleTestUnblock(action) {
    setTestErr('');
    setTestResult(null);
    setTestBusy(true);
    try {
      const res = await api.testUnblockStudent(testCode, testUser, action);
      setTestResult(res);
    } catch (err) {
      setTestErr(err.message);
    } finally {
      setTestBusy(false);
    }
  }

  function handleLogout() {
    setToken('');
    setUser(null);
    setWaState(null);
    setWaGroups([]);
    setSavedGroups([]);
    setGroupSearch('');
    setGroupsMsg('');
    setGroupsErr('');
    setGroupsVisible(true);
    setContestText('');
    setSavedContestCodes([]);
    setContestMsg('');
    setContestErr('');
    setCcState(null);
    setCcUsername('');
    setCcPassword('');
    setCcMsg('');
    setCcErr('');
    setMobileNumber('');
    setPassword('');
    setConfirmPassword('');
    setError('');
  }

  function statusBadgeClass(status) {
    if (status === 'ready') return 'badge badge-green';
    if (['initializing', 'qr_ready', 'authenticated'].includes(status)) return 'badge badge-amber';
    if (status === 'error' || status === 'gateway_offline') return 'badge badge-red';
    return 'badge badge-gray';
  }

  if (checkingSession) {
    return (
      <div className="auth-shell">
        <div className="auth-card">Checking session...</div>
      </div>
    );
  }

  if (user) {
    const status = waState?.status || 'disconnected';
    const isConnected = status === 'ready';
    const isResumingSaved =
      status === 'authenticated' || (Boolean(waState?.has_saved_session) && status === 'initializing');

    return (
      <div>
        <header className="topbar">
          <div className="brand-corner">
            <div className="logo-badge">
              <img src="/codechef-logo.png" alt="CodeChef Logo" />
            </div>
            <div>
              <div className="brand-name">CodeChef Support</div>
              <div className="brand-meta">{user.mobile_number}</div>
            </div>
          </div>
          <button className="btn btn-secondary" onClick={handleLogout}>
            Logout
          </button>
        </header>
        <main className="page-body">
          <div className="card">
            <div className="row-between">
              <div>
                <h2 style={{ margin: '0 0 4px' }}>
                  {isConnected ? 'WhatsApp Already Connected' : 'Connect WhatsApp'}
                </h2>
                <div style={{ color: 'var(--muted)', fontSize: '0.9rem' }}>
                  {waLoading
                    ? 'Checking your WhatsApp connection...'
                    : isConnected
                      ? `Your WhatsApp account is already connected${
                          waState?.phone_number ? ` (${waState.phone_number})` : ''
                        }.`
                      : isResumingSaved
                        ? 'Reconnecting your previously paired WhatsApp session...'
                        : 'Scan the QR code once with your WhatsApp mobile app to link your account.'}
                </div>
              </div>
              <span className={statusBadgeClass(status)}>
                {isConnected ? 'already connected' : status}
              </span>
            </div>

            {error && <div className="error-box" style={{ marginTop: 14 }}>{error}</div>}
            {waState?.last_error && (
              <div className="error-box" style={{ marginTop: 14 }}>{waState.last_error}</div>
            )}

            {!waLoading && (
              <div className="btn-row" style={{ marginTop: 18 }}>
                {!isConnected && !isResumingSaved && (
                  <button
                    className="btn"
                    style={{ width: 'auto', padding: '9px 16px' }}
                    onClick={handleConnectWhatsApp}
                    disabled={waBusy}
                  >
                    {waBusy ? 'Starting...' : 'Connect WhatsApp (Show QR)'}
                  </button>
                )}

                <button className="btn btn-secondary" onClick={handleRefreshWhatsApp}>
                  Refresh Status
                </button>

                {(isConnected || waState?.has_saved_session || status === 'qr_ready') && (
                  <button
                    className="btn btn-secondary"
                    onClick={() => handleDisconnectWhatsApp(true)}
                    disabled={waBusy}
                  >
                    Disconnect WhatsApp
                  </button>
                )}
              </div>
            )}

            {!isConnected && !isResumingSaved && waState?.qr_data_url && (
              <div className="qr-wrap">
                <div className="qr-box">
                  <img src={waState.qr_data_url} alt="WhatsApp QR Code" />
                </div>
                <div style={{ color: 'var(--muted)', fontSize: '0.92rem', lineHeight: 1.7 }}>
                  <strong style={{ color: 'var(--text)' }}>How to scan:</strong>
                  <br />
                  1. Open WhatsApp on your phone.
                  <br />
                  2. Tap <strong>Linked Devices → Link a Device</strong>.
                  <br />
                  3. Point your phone camera at this QR code.
                </div>
              </div>
            )}

            {!isConnected && status === 'initializing' && !isResumingSaved && !waState?.qr_data_url && (
              <p style={{ color: 'var(--muted)', marginTop: 16, marginBottom: 0 }}>
                Starting WhatsApp Web session... QR code will appear in a few seconds.
              </p>
            )}

            {isResumingSaved && (
              <p style={{ color: 'var(--amber)', marginTop: 16, marginBottom: 0 }}>
                Saved session found — connecting automatically without QR code...
              </p>
            )}

            {isConnected && (
              <p style={{ color: 'var(--green)', marginTop: 16, marginBottom: 0 }}>
                Already connected{waState?.phone_number ? ` (${waState.phone_number})` : ''}. Ready for the next step.
              </p>
            )}

            <div className="section-divider" />

            <div className="row-between">
              <div>
                <h3 style={{ margin: '0 0 3px', fontSize: '1.05rem' }}>
                  Allowed WhatsApp Groups
                </h3>
                <div style={{ color: 'var(--muted)', fontSize: '0.86rem' }}>
                  Check the WhatsApp groups you want to give bot access to.
                </div>
              </div>
              <span className="badge badge-gray">
                {waGroups.length > 0
                  ? `${waGroups.filter((g) => g.is_selected).length} selected`
                  : `${savedGroups.length} saved`}
              </span>
            </div>

            {groupsErr && <div className="error-box" style={{ marginTop: 12 }}>{groupsErr}</div>}
            {groupsMsg && (
              <p style={{ color: 'var(--green)', marginTop: 12, marginBottom: 0, fontSize: '0.88rem', fontWeight: 600 }}>
                {groupsMsg}
              </p>
            )}

            <div className="btn-row" style={{ marginTop: 12 }}>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={groupsLoading || !isConnected}
                onClick={() => handleLoadGroups(false)}
              >
                {groupsLoading
                  ? 'Loading Groups...'
                  : waGroups.length > 0
                    ? 'Refresh Groups'
                    : 'Show All WhatsApp Groups'}
              </button>

              {waGroups.length > 0 && (
                <>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => setGroupsVisible((v) => !v)}
                  >
                    {groupsVisible ? 'Hide Groups' : 'Show Groups'}
                  </button>
                  {groupsVisible && (
                    <>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() => setAllGroupsSelected(true)}
                      >
                        Select All
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() => setAllGroupsSelected(false)}
                      >
                        Clear All
                      </button>
                    </>
                  )}
                  <button
                    type="button"
                    className="btn"
                    style={{ width: 'auto', padding: '8px 18px' }}
                    disabled={groupsSaving}
                    onClick={handleSaveGroups}
                  >
                    {groupsSaving ? 'Saving...' : 'Save Selected Groups'}
                  </button>
                </>
              )}
            </div>

            {!isConnected && (
              <p style={{ color: 'var(--muted)', marginTop: 10, marginBottom: 0, fontSize: '0.85rem' }}>
                Wait until WhatsApp status is <strong>already connected</strong> to load your groups.
              </p>
            )}

            {waGroups.length > 0 && !groupsVisible && savedGroups.length > 0 && (
              <div className="code-chip-row">
                {savedGroups.map((g) => (
                  <span key={g.group_jid} className="code-chip" style={{ color: 'var(--text)' }}>
                    {g.group_name}
                  </span>
                ))}
              </div>
            )}

            {waGroups.length > 0 && groupsVisible && (
              <>
                <div className="field" style={{ marginTop: 12, marginBottom: 4 }}>
                  <input
                    placeholder="Search WhatsApp groups..."
                    value={groupSearch}
                    onChange={(e) => setGroupSearch(e.target.value)}
                  />
                </div>
                <div className="group-list">
                  {waGroups
                    .filter((g) =>
                      !groupSearch.trim()
                        ? true
                        : g.group_name.toLowerCase().includes(groupSearch.trim().toLowerCase())
                    )
                    .map((g) => (
                      <label
                        key={g.group_jid}
                        className={`group-item ${g.is_selected ? 'selected' : ''}`}
                      >
                        <div className="group-item-left">
                          <input
                            type="checkbox"
                            checked={Boolean(g.is_selected)}
                            onChange={() => toggleGroupSelection(g.group_jid)}
                          />
                          <span className="group-name">{g.group_name}</span>
                        </div>
                        <span className="group-meta">
                          {g.participants_count ? `${g.participants_count} members` : ''}
                        </span>
                      </label>
                    ))}
                </div>
              </>
            )}

            <div className="section-divider" />

            <div className="row-between">
              <div>
                <h3 style={{ margin: '0 0 3px', fontSize: '1.05rem' }}>
                  Today&apos;s Contest Codes
                </h3>
                <div style={{ color: 'var(--muted)', fontSize: '0.86rem' }}>
                  Enter daily CodeChef contest codes for your colleges (one per line).
                </div>
              </div>
              <span className="badge badge-gray">
                {savedContestCodes.length} saved
              </span>
            </div>

            {contestErr && <div className="error-box" style={{ marginTop: 12 }}>{contestErr}</div>}
            {contestMsg && (
              <p style={{ color: 'var(--green)', marginTop: 12, marginBottom: 0, fontSize: '0.88rem', fontWeight: 600 }}>
                {contestMsg}
              </p>
            )}

            <form onSubmit={handleSaveContestCodes} style={{ marginTop: 12 }}>
              <div className="field" style={{ marginBottom: 12 }}>
                <label>Contest Codes</label>
                <textarea
                  className="contest-textarea"
                  placeholder="Enter the contest codes on separate lines"
                  value={contestText}
                  onChange={(e) => {
                    setContestText(e.target.value);
                    setContestMsg('');
                  }}
                />
              </div>

              <div className="btn-row">
                <button
                  type="submit"
                  className="btn"
                  style={{ width: 'auto', padding: '9px 18px' }}
                  disabled={contestSaving}
                >
                  {contestSaving ? 'Saving...' : 'Save Contest Codes'}
                </button>
                {contestText && (
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => {
                      setContestText('');
                      setContestMsg('');
                    }}
                  >
                    Clear Text
                  </button>
                )}
              </div>
            </form>

            {savedContestCodes.length > 0 && (
              <div className="code-chip-row">
                {savedContestCodes.map((code) => (
                  <a
                    key={code}
                    className="code-chip"
                    href={`https://www.codechef.com/manage/${code}?tab=assessment_users`}
                    target="_blank"
                    rel="noreferrer"
                    title={`Open ${code} Manage Users`}
                  >
                    {code}
                  </a>
                ))}
              </div>
            )}
          </div>

          <div className="card" style={{ marginTop: 20 }}>
            <div className="row-between">
              <div>
                <h2 style={{ margin: '0 0 4px' }}>CodeChef Admin Login</h2>
                <div style={{ color: 'var(--muted)', fontSize: '0.9rem' }}>
                  One exclusive CodeChef login inside your dedicated Chrome profile (
                  <span style={{ fontFamily: 'monospace' }}>
                    {ccState?.chrome_profile_key || `user_${user.mobile_number}`}
                  </span>
                  ).
                </div>
              </div>
              <span
                className={
                  ccState?.codechef_connected
                    ? 'badge badge-green'
                    : ccState?.has_credentials
                      ? 'badge badge-amber'
                      : 'badge badge-gray'
                }
              >
                {ccState?.codechef_connected
                  ? 'connected'
                  : ccState?.has_credentials
                    ? 'saved'
                    : 'not connected'}
              </span>
            </div>

            {ccErr && <div className="error-box" style={{ marginTop: 14 }}>{ccErr}</div>}
            {ccMsg && (
              <p style={{ color: 'var(--green)', marginTop: 14, marginBottom: 0, fontSize: '0.9rem' }}>
                {ccMsg}
              </p>
            )}

            {ccState?.has_credentials ? (
              <div style={{ marginTop: 16 }}>
                <div style={{ fontSize: '0.92rem', marginBottom: 14 }}>
                  Logged in as: <strong>{ccState.codechef_username}</strong>
                </div>
                <div className="btn-row">
                  <button
                    className="btn"
                    style={{ width: 'auto', padding: '8px 14px' }}
                    onClick={handleVerifyCodeChef}
                    disabled={ccBusy}
                  >
                    {ccBusy ? 'Checking...' : 'Verify / Login in Chrome'}
                  </button>
                  <button className="btn btn-secondary" onClick={handleOpenCodeChefBrowser}>
                    Open Chrome Login Window
                  </button>
                  <button
                    className="btn btn-secondary"
                    onClick={handleDisconnectCodeChef}
                    disabled={ccBusy}
                  >
                    Switch / Disconnect CodeChef
                  </button>
                </div>
              </div>
            ) : (
              <form onSubmit={handleConnectCodeChef} style={{ marginTop: 16 }}>
                <div className="field">
                  <label>CodeChef Username or Email</label>
                  <input
                    required
                    placeholder="e.g. nileshbhila@codechef.com"
                    value={ccUsername}
                    onChange={(e) => setCcUsername(e.target.value)}
                  />
                </div>
                <div className="field">
                  <label>CodeChef Password</label>
                  <input
                    type="password"
                    required
                    placeholder="Enter CodeChef password"
                    value={ccPassword}
                    onChange={(e) => setCcPassword(e.target.value)}
                  />
                </div>
                <button
                  type="submit"
                  className="btn"
                  style={{ width: 'auto', padding: '9px 18px' }}
                  disabled={ccBusy}
                >
                  {ccBusy ? 'Connecting...' : 'Save & Connect CodeChef'}
                </button>
              </form>
            )}
          </div>

          <div className="card" style={{ marginTop: 20 }}>
            <div className="row-between">
              <div>
                <h2 style={{ margin: '0 0 4px' }}>Test Student Unblock (Temporary)</h2>
                <div style={{ color: 'var(--muted)', fontSize: '0.9rem' }}>
                  Enter assessment code and student username to check and unblock the blue toggle live.
                </div>
              </div>
              <span className="badge badge-amber">test only</span>
            </div>

            {testErr && <div className="error-box" style={{ marginTop: 14 }}>{testErr}</div>}

            <div style={{ marginTop: 16 }}>
              <div className="field">
                <label>Assessment Code</label>
                <input
                  placeholder="e.g. MITJAVA01"
                  value={testCode}
                  onChange={(e) => setTestCode(e.target.value)}
                />
              </div>
              <div className="field">
                <label>Student CodeChef Username</label>
                <input
                  placeholder="e.g. madhura1"
                  value={testUser}
                  onChange={(e) => setTestUser(e.target.value)}
                />
              </div>
              <div className="btn-row">
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={testBusy || !testCode.trim() || !testUser.trim()}
                  onClick={() => handleTestUnblock('check')}
                >
                  {testBusy ? 'Running...' : 'Check Status'}
                </button>
                <button
                  type="button"
                  className="btn"
                  style={{ width: 'auto', padding: '9px 18px' }}
                  disabled={testBusy || !testCode.trim() || !testUser.trim()}
                  onClick={() => handleTestUnblock('unblock')}
                >
                  {testBusy ? 'Running...' : 'Check & Unblock Student'}
                </button>
              </div>
            </div>

            {testResult && (
              <div style={{ marginTop: 16 }}>
                <div
                  style={{
                    color: testResult.success ? 'var(--green)' : 'var(--red)',
                    fontWeight: 700,
                    marginBottom: 6,
                  }}
                >
                  {testResult.message}
                </div>
                <div style={{ color: 'var(--muted)', fontSize: '0.86rem' }}>
                  Status: <strong>{testResult.student_status}</strong> (before:{' '}
                  {testResult.before_status || '-'} → after: {testResult.after_status || '-'})
                </div>
              </div>
            )}
          </div>
        </main>
      </div>
    );
  }

  return (
    <div className="auth-shell">
      <div className="brand-corner auth-corner-brand">
        <div className="logo-badge">
          <img src="/codechef-logo.png" alt="CodeChef Logo" />
        </div>
        <div>
          <div className="brand-name">CodeChef Support</div>
          <div className="brand-meta">Operations Console</div>
        </div>
      </div>
      <div className="auth-card">
        <h1 className="auth-title">
          {mode === 'login' ? 'Support Login' : 'Create Support Account'}
        </h1>
        <p className="auth-sub">
          {mode === 'login'
            ? 'Sign in with your mobile number and password.'
            : 'Register using your mobile number and password.'}
        </p>

        {error && <div className="error-box">{error}</div>}

        <form onSubmit={handleSubmit}>
          <div className="field">
            <label>Mobile Number</label>
            <input
              type="tel"
              required
              placeholder="e.g. 9876543210"
              value={mobileNumber}
              onChange={(e) => setMobileNumber(e.target.value)}
            />
          </div>

          <div className="field">
            <label>Password</label>
            <input
              type="password"
              required
              minLength={4}
              placeholder="Enter password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </div>

          {mode === 'register' && (
            <div className="field">
              <label>Confirm Password</label>
              <input
                type="password"
                required
                minLength={4}
                placeholder="Re-enter password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
              />
            </div>
          )}

          <button type="submit" className="btn" disabled={busy}>
            {busy ? 'Please wait...' : mode === 'login' ? 'Login' : 'Register'}
          </button>
        </form>

        <div className="switch-row">
          {mode === 'login' ? (
            <>
              Don&apos;t have an account?{' '}
              <button
                type="button"
                className="link-btn"
                onClick={() => {
                  setMode('register');
                  setError('');
                }}
              >
                Register
              </button>
            </>
          ) : (
            <>
              Already registered?{' '}
              <button
                type="button"
                className="link-btn"
                onClick={() => {
                  setMode('login');
                  setError('');
                }}
              >
                Login
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
