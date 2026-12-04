import asyncio
import shutil
import sys
import zlib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Coroutine

from app.config import BASE_DIR, get_settings
from app.models import get_assessment_url


@dataclass
class AutomationResult:
    success: bool
    mode: str
    assessment_code: str
    manage_url: str
    username: str
    student_status: str  # "blocked" | "unblocked" | "not_found" | "login_required" | "unknown"
    before_status: str = ""
    after_status: str = ""
    message: str = ""
    screenshot_path: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# Selectors for CodeChef's Users Participated in Assessments page (?tab=assessment_users).
CODECHEF_SELECTORS = {
    "search_input_candidates": [
        "input[placeholder*='Type to search' i]",
        "input[placeholder*='Search' i]",
        "input[placeholder*='username' i]",
        "input[type='search']",
        "input[name*='search' i]",
    ],
    "confirm_modal_candidates": [
        "[role='dialog'] button:has-text('Confirm')",
        "[role='dialog'] button:has-text('Yes')",
        "[role='dialog'] button:has-text('Unblock')",
        "button:has-text('Confirm')",
    ],
}


def _run_in_proactor_loop(coro_fn: Callable[[], Coroutine[Any, Any, Any]]) -> Any:
    """Run an async Playwright coroutine on a dedicated Windows ProactorEventLoop thread.

    uvicorn --reload on Windows uses SelectorEventLoop, which does not support
    asyncio subprocess creation required by Playwright.
    """
    loop = asyncio.WindowsProactorEventLoopPolicy().new_event_loop()
    try:
        asyncio.set_event_loop(loop)
        return loop.run_until_complete(coro_fn())
    finally:
        try:
            loop.close()
        except Exception:
            pass


async def _run_playwright(coro_fn: Callable[[], Coroutine[Any, Any, Any]]) -> Any:
    if sys.platform == "win32":
        return await asyncio.to_thread(_run_in_proactor_loop, coro_fn)
    return await coro_fn()


class CodeChefAutomationService:
    """Handles CodeChef assessment navigation, student lookup, and unblocking."""

    def __init__(self) -> None:
        self._mock_registry: dict[tuple[str, str], str] = {
            ("MITJAVA01", "nilesh123"): "blocked",
            ("MITJAVA01", "rahul_k"): "blocked",
            ("MITJAVA01", "active_user"): "unblocked",
        }
        self._profile_locks: dict[str, asyncio.Lock] = {}
        self._active_login_browsers: set[str] = set()

    def _cdp_port(self, operator_key: str, profile_dir: str = "") -> int:
        key = str(self._profile_dir(operator_key, profile_dir).resolve())
        return 19000 + (zlib.crc32(key.encode("utf-8")) % 900)

    def _profile_dir(self, operator_key: str, custom_dir: str = "") -> Path:
        if custom_dir:
            p = Path(custom_dir)
            p.mkdir(parents=True, exist_ok=True)
            return p
        settings = get_settings()
        base = Path(settings.codechef_chrome_user_data_dir).parent
        target = base / (operator_key or "default")
        target.mkdir(parents=True, exist_ok=True)
        return target

    def _get_lock(self, operator_key: str, profile_dir: str = "") -> asyncio.Lock:
        key = str(self._profile_dir(operator_key, profile_dir).resolve())
        lock = self._profile_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._profile_locks[key] = lock
        return lock

    async def clear_profile_session(self, operator_key: str, profile_dir: str = "") -> str:
        """Reset an admin's isolated Chrome profile so only one CodeChef login is stored per Chrome."""
        async with self._get_lock(operator_key, profile_dir):
            target = self._profile_dir(operator_key, profile_dir)
            shutil.rmtree(target, ignore_errors=True)
            target.mkdir(parents=True, exist_ok=True)
            return str(target)

    def _artifacts_dir(self) -> Path:
        path = BASE_DIR / "automation_artifacts"
        path.mkdir(parents=True, exist_ok=True)
        return path

    async def verify_or_login(
        self,
        *,
        operator_key: str,
        username: str,
        password: str,
        profile_dir: str = "",
        mode_override: str | None = None,
    ) -> dict[str, Any]:
        """Ensure this Chrome profile is logged in exclusively with this single CodeChef account."""
        settings = get_settings()
        mode = mode_override or settings.codechef_mode
        resolved_dir = str(self._profile_dir(operator_key, profile_dir))

        if mode != "live":
            return {
                "success": True,
                "connected": True,
                "mode": "mock",
                "username": username,
                "profile_dir": resolved_dir,
                "message": f"Saved CodeChef login '{username}' for isolated Chrome profile.",
            }

        async with self._get_lock(operator_key, profile_dir):
            return await _run_playwright(
                lambda: self._live_verify_or_login(operator_key, username, password, profile_dir)
            )

    async def open_assessment(
        self,
        assessment_code: str,
        operator_key: str = "default",
        profile_dir: str = "",
        email: str = "",
        password: str = "",
        mode_override: str | None = None,
    ) -> dict[str, Any]:
        settings = get_settings()
        mode = mode_override or settings.codechef_mode
        url = get_assessment_url(assessment_code)

        if mode != "live":
            return {
                "success": True,
                "mode": "mock",
                "assessment_code": assessment_code,
                "manage_url": url,
                "message": f"[MOCK] Opened {url}",
            }

        async with self._get_lock(operator_key, profile_dir):
            return await _run_playwright(
                lambda: self._live_open_assessment(
                    assessment_code, url, operator_key, profile_dir, email, password
                )
            )

    async def search_student_and_check_status(
        self,
        assessment_code: str,
        username: str,
        operator_key: str = "default",
        profile_dir: str = "",
        email: str = "",
        password: str = "",
        mode_override: str | None = None,
    ) -> AutomationResult:
        settings = get_settings()
        mode = mode_override or settings.codechef_mode
        url = get_assessment_url(assessment_code)

        if mode != "live":
            return self._mock_check(assessment_code, url, username)

        async with self._get_lock(operator_key, profile_dir):
            return await _run_playwright(
                lambda: self._live_search_or_unblock(
                    assessment_code=assessment_code,
                    manage_url=url,
                    username=username,
                    operator_key=operator_key,
                    profile_dir=profile_dir,
                    email=email,
                    password=password,
                    perform_unblock=False,
                )
            )

    async def unblock_and_verify(
        self,
        assessment_code: str,
        username: str,
        operator_key: str = "default",
        profile_dir: str = "",
        email: str = "",
        password: str = "",
        mode_override: str | None = None,
    ) -> AutomationResult:
        settings = get_settings()
        mode = mode_override or settings.codechef_mode
        url = get_assessment_url(assessment_code)

        if mode != "live":
            return self._mock_unblock(assessment_code, url, username)

        async with self._get_lock(operator_key, profile_dir):
            return await _run_playwright(
                lambda: self._live_search_or_unblock(
                    assessment_code=assessment_code,
                    manage_url=url,
                    username=username,
                    operator_key=operator_key,
                    profile_dir=profile_dir,
                    email=email,
                    password=password,
                    perform_unblock=True,
                )
            )

    async def launch_login_browser(
        self,
        operator_key: str = "default",
        profile_dir: str = "",
        target_url: str = "https://www.codechef.com/login",
    ) -> dict[str, Any]:
        """Open a visible persistent browser window for one-time manual CodeChef login."""
        resolved_dir = self._profile_dir(operator_key, profile_dir)
        key = str(resolved_dir.resolve())
        cdp_port = self._cdp_port(operator_key, profile_dir)

        if key in self._active_login_browsers:
            return {
                "success": True,
                "operator_key": operator_key,
                "profile_dir": str(resolved_dir),
                "target_url": target_url,
                "message": "Chrome login window is already open. Sign in to CodeChef there, then click Check & Unblock Student.",
            }

        self._active_login_browsers.add(key)
        asyncio.create_task(
            _run_playwright(
                lambda: self._live_launch_login_browser(resolved_dir, target_url, cdp_port, key)
            )
        )
        return {
            "success": True,
            "operator_key": operator_key,
            "profile_dir": str(resolved_dir),
            "target_url": target_url,
            "message": "Launched Chrome login window. Sign in to CodeChef (you can keep it open or close it after login).",
        }

    async def _live_launch_login_browser(
        self, resolved_dir: Path, target_url: str, cdp_port: int, lock_key: str
    ) -> None:
        from playwright.async_api import async_playwright

        launch_args = [f"--remote-debugging-port={cdp_port}"]
        try:
            async with async_playwright() as p:
                try:
                    context = await p.chromium.launch_persistent_context(
                        user_data_dir=str(resolved_dir),
                        headless=False,
                        args=launch_args,
                    )
                except Exception:
                    context = await p.chromium.launch_persistent_context(
                        user_data_dir=str(resolved_dir),
                        channel="chrome",
                        headless=False,
                        args=launch_args,
                    )
                try:
                    page = context.pages[0] if context.pages else await context.new_page()
                    try:
                        await page.goto(target_url, wait_until="domcontentloaded")
                    except Exception:
                        pass
                    try:
                        await page.wait_for_event("close", timeout=600_000)
                    except Exception:
                        pass
                finally:
                    try:
                        await context.close()
                    except Exception:
                        pass
        finally:
            self._active_login_browsers.discard(lock_key)

    def _mock_check(self, assessment_code: str, url: str, username: str) -> AutomationResult:
        clean_user = username.strip()
        if clean_user.lower().startswith("unknown_"):
            return AutomationResult(
                success=False,
                mode="mock",
                assessment_code=assessment_code,
                manage_url=url,
                username=clean_user,
                student_status="not_found",
                before_status="not_found",
                after_status="not_found",
                message=f"[MOCK] Student '{clean_user}' not found in {assessment_code}.",
            )

        key = (assessment_code.upper(), clean_user.lower())
        status = self._mock_registry.get(key, "blocked")
        return AutomationResult(
            success=True,
            mode="mock",
            assessment_code=assessment_code,
            manage_url=url,
            username=clean_user,
            student_status=status,
            before_status=status,
            after_status=status,
            message=f"[MOCK] Student '{clean_user}' status in {assessment_code}: {status}.",
        )

    def _mock_unblock(self, assessment_code: str, url: str, username: str) -> AutomationResult:
        check = self._mock_check(assessment_code, url, username)
        if check.student_status == "not_found":
            return check

        key = (assessment_code.upper(), username.strip().lower())
        before = check.student_status
        if before == "unblocked":
            return AutomationResult(
                success=True,
                mode="mock",
                assessment_code=assessment_code,
                manage_url=url,
                username=username.strip(),
                student_status="unblocked",
                before_status="unblocked",
                after_status="unblocked",
                message=f"[MOCK] Student '{username}' was already unblocked in {assessment_code}.",
            )

        self._mock_registry[key] = "unblocked"
        return AutomationResult(
            success=True,
            mode="mock",
            assessment_code=assessment_code,
            manage_url=url,
            username=username.strip(),
            student_status="unblocked",
            before_status=before,
            after_status="unblocked",
            message=f"[MOCK] Unblocked '{username}' in {assessment_code} and verified.",
        )

    async def _open_context(self, playwright: Any, operator_key: str, profile_dir: str):
        settings = get_settings()
        if settings.codechef_cdp_url:
            browser = await playwright.chromium.connect_over_cdp(settings.codechef_cdp_url)
            context = browser.contexts[0] if browser.contexts else await browser.new_context()
            return browser, context, True

        # If an interactive login browser window is already open for this profile, reuse it over CDP
        cdp_port = self._cdp_port(operator_key, profile_dir)
        try:
            browser = await playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{cdp_port}")
            context = browser.contexts[0] if browser.contexts else await browser.new_context()
            return browser, context, True
        except Exception:
            pass

        resolved_dir = self._profile_dir(operator_key, profile_dir)
        launch_args = [f"--remote-debugging-port={cdp_port}"]
        try:
            context = await playwright.chromium.launch_persistent_context(
                user_data_dir=str(resolved_dir),
                headless=settings.codechef_headless,
                args=launch_args,
            )
        except Exception:
            context = await playwright.chromium.launch_persistent_context(
                user_data_dir=str(resolved_dir),
                channel="chrome",
                headless=settings.codechef_headless,
                args=launch_args,
            )
        return None, context, False

    async def _find_first_locator(self, page: Any, selectors: list[str], username: str = ""):
        for raw_sel in selectors:
            sel = raw_sel.format(username=username) if "{username}" in raw_sel else raw_sel
            loc = page.locator(sel).first
            try:
                if await loc.count() > 0 and await loc.is_visible():
                    return loc
            except Exception:
                continue
        return None

    async def _needs_login(self, page: Any) -> bool:
        """Detect CodeChef unauthenticated state (either /login URL or 403 Access denied page)."""
        if "login" in page.url.lower():
            return True
        try:
            has_search = await page.locator("input[placeholder*='Type to search' i]").count() > 0
            if has_search:
                return False
            body_text = (await page.locator("body").inner_text()).lower()
            if "access denied" in body_text or "you don't have permissions for this page" in body_text:
                return True
            has_login_btn = await page.locator("header a:has-text('Login'), nav a:has-text('Login'), a[href*='/login']:has-text('Login')").count() > 0
            return has_login_btn
        except Exception:
            return False

    async def _attempt_auto_login(
        self,
        page: Any,
        manage_url: str,
        email: str,
        password: str,
    ) -> tuple[bool, str]:
        """Log in using the operator's saved CodeChef username/password if no CAPTCHA blocks the form."""
        if not email or not password:
            return False, "No saved CodeChef username/password. Save credentials or use Open Chrome Login Window."

        if "login" not in page.url.lower():
            try:
                await page.goto("https://www.codechef.com/login", wait_until="domcontentloaded")
            except Exception:
                pass
            await page.wait_for_timeout(1500)

        captcha_loc = page.locator(
            "iframe[src*='recaptcha' i], iframe[src*='hcaptcha' i], iframe[src*='turnstile' i]"
        )
        if await captcha_loc.count() > 0:
            return (
                False,
                "Login page presented a human verification challenge. Complete one-time sign-in via Open Chrome Login Window.",
            )

        email_input = await self._find_first_locator(
            page,
            [
                "form#edit-ajax-login-form input#edit-name",
                "form#edit-ajax-login-form input[name='name']",
                "input#edit-name",
                "input[placeholder*='Username or Email' i]",
            ],
        )
        pass_input = await self._find_first_locator(
            page,
            [
                "form#edit-ajax-login-form input#edit-pass",
                "form#edit-ajax-login-form input[name='pass']",
                "input#edit-pass",
            ],
        )
        submit_btn = await self._find_first_locator(
            page,
            [
                "form#edit-ajax-login-form input#edit-submit-button",
                "form#edit-ajax-login-form input[type='submit']",
                "form#edit-ajax-login-form button[type='submit']",
                "input#edit-submit",
            ],
        )
        if email_input is None or pass_input is None or submit_btn is None:
            return False, "Could not find CodeChef login form fields. Use Open Chrome Login Window once."

        await email_input.fill(email)
        await pass_input.fill(password)
        await submit_btn.click()
        await page.wait_for_timeout(3500)

        if "login" in page.url.lower():
            return False, "Auto-login stayed on /login. Check username/password or sign in once via Open Chrome Login Window."

        await page.goto(manage_url, wait_until="domcontentloaded")
        await page.wait_for_timeout(2000)
        if await self._needs_login(page):
            return False, "Still not authorized on manage page after login. Verify admin permissions or use Open Chrome Login Window."

        return True, "Logged in automatically with operator credentials."

    async def _live_verify_or_login(
        self,
        operator_key: str,
        username: str,
        password: str,
        profile_dir: str,
    ) -> dict[str, Any]:
        from playwright.async_api import async_playwright

        settings = get_settings()
        resolved_dir = str(self._profile_dir(operator_key, profile_dir))
        async with async_playwright() as p:
            browser, context, is_cdp = await self._open_context(p, operator_key, profile_dir)
            page = None
            try:
                page = await context.new_page()
                page.set_default_timeout(settings.codechef_timeout_ms)
                target = "https://www.codechef.com/manage"
                await page.goto(target, wait_until="domcontentloaded")
                await page.wait_for_timeout(1500)

                if await self._needs_login(page):
                    ok, msg = await self._attempt_auto_login(page, target, username, password)
                    return {
                        "success": ok,
                        "connected": ok,
                        "mode": "live",
                        "username": username,
                        "profile_dir": resolved_dir,
                        "message": msg,
                    }

                return {
                    "success": True,
                    "connected": True,
                    "mode": "live",
                    "username": username,
                    "profile_dir": resolved_dir,
                    "message": f"Chrome profile is already logged into CodeChef ({page.url}).",
                }
            finally:
                if is_cdp:
                    if page is not None:
                        try:
                            await page.close()
                        except Exception:
                            pass
                    await browser.close()
                else:
                    await context.close()

    async def _live_open_assessment(
        self,
        assessment_code: str,
        manage_url: str,
        operator_key: str,
        profile_dir: str,
        email: str,
        password: str,
    ) -> dict[str, Any]:
        from playwright.async_api import async_playwright

        settings = get_settings()
        async with async_playwright() as p:
            browser, context, is_cdp = await self._open_context(p, operator_key, profile_dir)
            page = None
            try:
                page = await context.new_page()
                page.set_default_timeout(settings.codechef_timeout_ms)
                await page.goto(manage_url, wait_until="domcontentloaded")
                await page.wait_for_timeout(1500)

                if await self._needs_login(page):
                    logged_in, login_msg = await self._attempt_auto_login(
                        page, manage_url, email, password
                    )
                    if not logged_in:
                        screenshot_file = self._artifacts_dir() / f"{assessment_code}_{operator_key}_login.png"
                        await page.screenshot(path=str(screenshot_file), full_page=False)
                        return {
                            "success": False,
                            "mode": "live",
                            "assessment_code": assessment_code,
                            "manage_url": manage_url,
                            "current_url": page.url,
                            "screenshot_path": str(screenshot_file),
                            "message": login_msg,
                        }

                current_url = page.url
                screenshot_file = self._artifacts_dir() / f"{assessment_code}_{operator_key}.png"
                await page.screenshot(path=str(screenshot_file), full_page=False)

                return {
                    "success": True,
                    "mode": "live",
                    "assessment_code": assessment_code,
                    "manage_url": manage_url,
                    "current_url": current_url,
                    "screenshot_path": str(screenshot_file),
                    "message": f"Opened {current_url}",
                }
            finally:
                if is_cdp:
                    if page is not None:
                        try:
                            await page.close()
                        except Exception:
                            pass
                    await browser.close()
                else:
                    await context.close()

    async def _find_student_row(self, page: Any, username: str):
        """Find the exact student row inside the 'Users Participated' table (with 'Is Blocked' column)."""
        scoped_table = page.locator("table:has(th:has-text('Is Blocked'))").first
        if await scoped_table.count() > 0:
            rows = scoped_table.locator("tbody tr")
        else:
            rows = page.locator("tbody tr, [role='row']")

        count = await rows.count()
        target = username.strip().lower()
        for idx in range(count):
            row = rows.nth(idx)
            try:
                first_cell = row.locator("td, [role='cell']").first
                if await first_cell.count() > 0:
                    cell_text = (await first_cell.inner_text()).strip().lower()
                    if cell_text == target:
                        return row
            except Exception:
                continue

        if await scoped_table.count() > 0:
            fallback = scoped_table.locator(f"tbody tr:has-text('{username}')").first
        else:
            fallback = page.locator(f"tr:has-text('{username}'), [role='row']:has-text('{username}')").first
        return fallback if await fallback.count() > 0 else None

    async def _get_is_blocked_col_index(self, page: Any) -> int:
        try:
            idx = await page.evaluate(
                """() => {
                    const tables = Array.from(document.querySelectorAll('table'));
                    for (const tbl of tables) {
                        const headers = Array.from(tbl.querySelectorAll('thead th'));
                        for (let i = 0; i < headers.length; i++) {
                            if ((headers[i].innerText || '').toLowerCase().includes('is blocked')) {
                                return i;
                            }
                        }
                    }
                    const headers = Array.from(document.querySelectorAll('thead th, [role="columnheader"]'));
                    for (let i = 0; i < headers.length; i++) {
                        if ((headers[i].innerText || '').toLowerCase().includes('is blocked')) {
                            return i;
                        }
                    }
                    return 8;
                }"""
            )
            return int(idx)
        except Exception:
            return 8

    async def _inspect_block_toggle(self, page: Any, row_locator: Any) -> tuple[bool, Any]:
        col_idx = await self._get_is_blocked_col_index(page)
        cells = row_locator.locator("td, [role='cell']")
        cell_count = await cells.count()
        target_cell = cells.nth(col_idx) if cell_count > col_idx else row_locator

        cb = target_cell.locator("input[type='checkbox']").first
        if await cb.count() > 0:
            checked = await cb.is_checked()
            clickable = target_cell.locator("label, .MuiSwitch-root, [role='switch'], input[type='checkbox']").first
            return checked, (clickable if await clickable.count() > 0 else cb)

        aria_switch = target_cell.locator("[role='switch'], [aria-checked]").first
        if await aria_switch.count() > 0:
            aria_val = (await aria_switch.get_attribute("aria-checked") or "").lower()
            if aria_val in ("true", "false"):
                return aria_val == "true", aria_switch

        is_blue_or_active = await target_cell.evaluate(
            """(el) => {
                const nodes = [el, ...el.querySelectorAll('*')];
                for (const node of nodes) {
                    const cls = (node.className && typeof node.className === 'string') ? node.className : '';
                    if (/Mui-checked|checked|is-checked|active/i.test(cls)) {
                        return true;
                    }
                    const style = window.getComputedStyle(node);
                    for (const prop of ['backgroundColor', 'color', 'borderColor']) {
                        const val = style[prop] || '';
                        const m = val.match(/rgba?\\((\\d+),\\s*(\\d+),\\s*(\\d+)/);
                        if (m) {
                            const r = Number(m[1]), g = Number(m[2]), b = Number(m[3]);
                            if (b >= 120 && b - r >= 35) {
                                return true;
                            }
                        }
                    }
                }
                return false;
            }"""
        )
        clickable = target_cell.locator("button, [role='switch'], label, span, div").first
        return bool(is_blue_or_active), (clickable if await clickable.count() > 0 else target_cell)

    async def _search_student_on_page(self, page: Any, username: str) -> tuple[bool, str]:
        search_input = await self._find_first_locator(page, CODECHEF_SELECTORS["search_input_candidates"])
        if search_input is None:
            return False, "Could not locate 'Type to search' input on Users Participated page."
        await search_input.click()
        await search_input.fill("")
        await search_input.fill(username)
        await page.keyboard.press("Enter")
        await page.wait_for_timeout(1500)
        return True, ""

    async def _live_search_or_unblock(
        self,
        *,
        assessment_code: str,
        manage_url: str,
        username: str,
        operator_key: str,
        profile_dir: str,
        email: str,
        password: str,
        perform_unblock: bool,
    ) -> AutomationResult:
        from playwright.async_api import async_playwright

        settings = get_settings()
        async with async_playwright() as p:
            browser, context, is_cdp = await self._open_context(p, operator_key, profile_dir)
            page = None
            try:
                page = await context.new_page()
                page.set_default_timeout(settings.codechef_timeout_ms)
                await page.goto(manage_url, wait_until="domcontentloaded")
                await page.wait_for_timeout(2000)

                if await self._needs_login(page):
                    logged_in, login_msg = await self._attempt_auto_login(
                        page, manage_url, email, password
                    )
                    if not logged_in:
                        return AutomationResult(
                            success=False,
                            mode="live",
                            assessment_code=assessment_code,
                            manage_url=manage_url,
                            username=username,
                            student_status="login_required",
                            message=login_msg,
                        )

                searched, search_err = await self._search_student_on_page(page, username)
                if not searched:
                    shot = self._artifacts_dir() / f"debug_{assessment_code}_{username}.png"
                    await page.screenshot(path=str(shot), full_page=True)
                    return AutomationResult(
                        success=False,
                        mode="live",
                        assessment_code=assessment_code,
                        manage_url=manage_url,
                        username=username,
                        student_status="unknown",
                        screenshot_path=str(shot),
                        message=search_err,
                    )

                row_locator = await self._find_student_row(page, username)
                if row_locator is None:
                    return AutomationResult(
                        success=False,
                        mode="live",
                        assessment_code=assessment_code,
                        manage_url=manage_url,
                        username=username,
                        student_status="not_found",
                        before_status="not_found",
                        after_status="not_found",
                        message=f"Student '{username}' not found in assessment {assessment_code}.",
                    )

                is_blocked_before, toggle_el = await self._inspect_block_toggle(page, row_locator)
                before_status = "blocked" if is_blocked_before else "unblocked"

                if not perform_unblock:
                    return AutomationResult(
                        success=True,
                        mode="live",
                        assessment_code=assessment_code,
                        manage_url=manage_url,
                        username=username,
                        student_status=before_status,
                        before_status=before_status,
                        after_status=before_status,
                        message=f"Live status for '{username}' in {assessment_code}: {before_status}.",
                    )

                if not is_blocked_before:
                    return AutomationResult(
                        success=True,
                        mode="live",
                        assessment_code=assessment_code,
                        manage_url=manage_url,
                        username=username,
                        student_status="unblocked",
                        before_status="unblocked",
                        after_status="unblocked",
                        message=f"Student '{username}' was already unblocked in {assessment_code}.",
                    )

                try:
                    await toggle_el.scroll_into_view_if_needed()
                except Exception:
                    pass
                await toggle_el.click(force=True)
                await page.wait_for_timeout(800)

                confirm_btn = await self._find_first_locator(
                    page, CODECHEF_SELECTORS["confirm_modal_candidates"]
                )
                if confirm_btn is not None:
                    await confirm_btn.click()
                await page.wait_for_timeout(1500)

                await page.reload(wait_until="domcontentloaded")
                await page.wait_for_timeout(1800)
                await self._search_student_on_page(page, username)
                row_after = await self._find_student_row(page, username)
                if row_after is not None:
                    still_blocked, _ = await self._inspect_block_toggle(page, row_after)
                else:
                    still_blocked = True

                after_status = "blocked" if still_blocked else "unblocked"
                shot = self._artifacts_dir() / f"verified_{assessment_code}_{username}.png"
                await page.screenshot(path=str(shot), full_page=False)

                return AutomationResult(
                    success=(after_status == "unblocked"),
                    mode="live",
                    assessment_code=assessment_code,
                    manage_url=manage_url,
                    username=username,
                    student_status=after_status,
                    before_status=before_status,
                    after_status=after_status,
                    screenshot_path=str(shot),
                    message=(
                        f"Successfully unblocked and verified '{username}' in {assessment_code}."
                        if after_status == "unblocked"
                        else f"Clicked unblock toggle for '{username}', but switch remained blue/blocked."
                    ),
                )
            finally:
                if is_cdp:
                    if page is not None:
                        try:
                            await page.close()
                        except Exception:
                            pass
                    await browser.close()
                else:
                    await context.close()


codechef_service = CodeChefAutomationService()
