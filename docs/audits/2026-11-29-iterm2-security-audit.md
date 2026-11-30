# iTerm2 configuration security audit — 2026-11-29

**Scope:** iTerm2 3.7.8, the `Default` profile (the only one), global preferences
(`~/Library/Preferences/com.googlecode.iterm2.plist`), `~/Library/Application Support/iTerm2/`,
and the shell integration hook in `~/.zshrc`. Read-only; nothing was changed.

## Method note: why not `it2ip` / `it2profile`

- `it2ip` is not installed; no iTerm2 utility has that name (the closest are `it2api` and `it2tip`).
- `it2profile` only prints an escape sequence that tells iTerm2 to switch the current
  session's profile. It cannot read settings, so it can't support an audit.
- `it2api` can inspect live sessions through the Python API, but it doesn't expose preferences.
  The preferences plist is the source of truth, so it was read directly with Python `plistlib`.
  The audit redacted secrets and did not copy any tokens into this report.

## Findings (most severe first)

### 1. Medium-high: both paste warnings are off and terminal apps can write the clipboard
- `NoSyncDoNotWarnBeforeMultilinePaste = True`
- `NoSyncDoNotWarnBeforePastingOneLineEndingInNewlineAtShellPrompt = True`
- `AllowClipboardAccess = True` (OSC 52: any program printing to the terminal, including a remote SSH host, can set your clipboard)

**Risk:** These settings combine into a pastejacking risk. A web page, a remote host, or a
malicious file printed with `cat` can put a command ending in a newline on your clipboard.
When you paste it, iTerm2 doesn't warn. zsh's bracketed paste is the only remaining guard,
and it doesn't apply inside REPLs, `sudo` prompts, or remote shells that lack it.
`NoSyncTurnOffBracketedPasteOnHostChange = True` is a good related setting.
**Fix:** Turn both paste warnings back on (Settings → Advanced → search "paste"). Turn off
"Applications in terminal may access clipboard" (General → Selection) unless you rely on
OSC 52 (for example tmux/nvim yank over SSH).

### 2. Medium: AI features send terminal content to OpenAI with broad tool permissions
- `EnableAI.secureSetting` and `AICompletions.secureSetting` are **root-owned admin locks set to true**.
- Vendor OpenAI (`AitermURL = https://api.openai.com/v1/responses`, model `gpt-5.5`).
- `AIPermissionCheckTerminalState = 1`, `AIPermissionViewManpages = 1`, function calling on,
  plus the hosted code interpreter, web search, and file search.
- `AI Safety Check = True` (good).

**Risk:** When the AI chat or completions run, terminal contents (which can include secrets,
tokens, and file paths) go to a third party. Because the root-owned `.secureSetting` files lock
the feature on, it can't be turned off in the UI without admin rights. Confirm that you created them.
**Fix:** If you don't use iTerm2 AI, delete the two `.secureSetting` files with sudo and turn off AI
in Settings → General → AI. If you do use it, set "Check terminal state" to *ask each time*.

### 3. Medium: Companion (remote device) pairing is enabled and paired
- `EnableCompanionPairing.secureSetting` is a **root-owned lock set to true** (changed today at 16:32).
- `NoSyncCompanionEverPaired = True`, push is authorized, and keychain material exists.
- The push token is stored in plaintext in the preferences plist (the file is mode 600, so the exposure is low).

**Risk:** A paired companion device can reach your terminal sessions remotely. This is a remote access path.
**Fix:** Check that the paired device is yours and that you still need it. If you don't, unpair it in
iTerm2 and remove the root-owned setting file.

### 4. Low-medium: the Python API server is enabled
- `EnableAPIServer = True`. There is no `disable-automation-auth` file, so each client app still needs your approval (good).

**Risk:** Any app you approve can read and type into every session.
**Fix:** Turn it off (General → Magic → Enable Python API) unless a script or integration needs it.
The Claude Code integration and `it2api` use it.

### 5. Low: escape sequences can change your profile and window title
- `PreventEscapeSequenceFromChangingProfile` is not set (this is what `it2profile` relies on).
- Title setting is at its default (allowed).

**Risk:** Output from untrusted programs can change your profile or window title, which allows UI spoofing.
**Fix:** Optional hardening: Settings → Advanced → "Prevent control sequences from changing the current profile".

### 6. Low: shell integration script was modified today
- `~/.iterm2_shell_integration.zsh` (mtime 2026-11-29 16:37) is sourced from `~/.zshrc:219`, and auto-load is on.

**Risk:** A script that runs in every shell is a persistence target.
**Fix:** If you didn't reinstall shell integration today, compare the file against
`curl -L https://iterm2.com/shell_integration/zsh`.

### 7. Informational
- Claude Code workgroup triggers and hooks are installed (`builtin.claudeCode` enter/exit triggers). This is expected.
- `log.0.txt` is mode 644 and contains tab titles. The parent directory is protected, so the exposure is minimal.
- Software update checks are on, but automatic install is not set.

## What is already in good shape
- Secure Keyboard Entry is on (`Secure Input = True`).
- The preferences plist and the API and daemon sockets are mode 600; `private/` is 700.
- Escape sequences can't clear scrollback history.
- No AutoLaunch or other scripts, and no dynamic profiles.
- Session logging is off, and scrollback is limited to 1,000 lines.
- Bracketed paste and focus reporting turn off when the host changes.
- The app prompts before quitting.

## Suggested order
1. Turn the paste warnings back on and decide on OSC 52 clipboard access (finding 1).
2. Verify the three root-owned `.secureSetting` locks and the companion pairing were intentional (findings 2 and 3).
3. Turn off the Python API if nothing needs it (finding 4).

## Status 2026-11-29
- Finding 3 (Companion pairing): the user confirmed the paired device is theirs and that they set it up today. Accepted; no action.
- Finding 6 (shell integration modified): the user confirmed they reinstalled it today. Accepted; no action.
- Open: findings 1, 2, 4 and 5.

## Status 2026-11-29 (fixes applied, rolled into msp)
- Finding 1 fixed: deleted both paste-warning suppressions (and their `_selection` keys) and set `AllowClipboardAccess = false`.
- Finding 2 fixed per user: `AIPermissionCheckTerminalState = 0` (ask each time). The AI admin locks stay as they are.
  Values come from iTerm2's Python API reference: 0 = ask each time, 1 = always allow, 2 = never allow.
- Finding 4 (Python API) left on by user choice. Finding 5 (escape sequences changing the profile) left as is by user choice.
- Backup taken before the change: `~/.msp/backups/com.googlecode.iterm2.20261129-170557.plist`
  (restore with `defaults import com.googlecode.iterm2 <file>`). Restart iTerm2 so cached values reload.
- The audit now ships in msp as `src/iterm2_audit.py`: `msp scan` collects it, `msp doctor` shows it under
  "Terminal (iTerm2)", and `msp doctor fix` applies it. It is skipped when iTerm2 isn't installed, even if old
  preferences remain on disk. Tests: `tests/test_iterm2_audit.py`; the full suite passed (373).

## Status 2026-11-29 (preferences model; TUI deferred to Phase 3)
- The user chose: iTerm2 settings are user preferences with secure defaults, and scan/doctor surface and fix any mismatch. The toggleable options are paste warnings (2), clipboard writes, clipboard reads (never/ask/always), Secure Keyboard Entry, Python API, and programs changing the profile. AI permissions stay a fixed doctor rule ("ask").
- Shipped: `msp iterm2 status | set | reset | apply`, the interactive menu, `~/.msp/preferences.json`, and doctor/scan/fix comparing iTerm2 to the preferences. `apply` uses the shared approval gate (`main.approval_gate`).
- The user's earlier decisions are recorded as preferences: `python_api = on`, `escape_profile_change = on`. Everything currently matches (8/8 checks ok after `msp scan quick`).
- Deferred to TUI Phase 3 at the user's suggestion (folded into the planned overhaul): see §13 of `docs/plans/2026-11-18-tui-command-surface-plan.md`. It covers the safe_write risk, approval tokens after a TUI confirm (today the TUI can't approve `doctor fix` or `iterm2 apply`), choice pickers, the iTerm2 page, and admin-password changes ("always allow clipboard reads").
- Verification: 33 tests in `tests/test_iterm2_audit.py`; the full suite passed (391). End-to-end checks: status, set/reset, a validation error, `apply --dry-run`, `apply` refused without a TTY, a mismatch reported by doctor and planned by `doctor fix --dry-run`, then restored.
