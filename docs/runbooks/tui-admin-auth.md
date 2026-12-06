# TUI administrator authorization

The TUI runs commands marked `needs_root` through `sudo -A`. `sudo` invokes
`src/tui_askpass.sh`, which opens the native macOS hidden-password dialog.
The helper writes the response directly to `sudo` over its askpass pipe. MSP
does not save or log the password. Canceling the dialog cancels the command.

The command runner continues to show the `msp` command, its streamed output,
and its exit status. `sudo` may reuse the normal macOS sudo timestamp during
its configured timeout, so a second action may not open another dialog.

## Optional Touch ID for sudo

Touch ID support is controlled by macOS PAM configuration and is not changed
by MSP. If you choose to enable it, first check whether
`/etc/pam.d/sudo_local` already exists and preserve its current contents. On
macOS versions that provide `/etc/pam.d/sudo_local.template`, Apple documents
copying that template to `sudo_local` and uncommenting the `pam_tid.so` line.
This is an administrator-managed system change: MSP does not create or edit
PAM files. Keep a working password-based sudo path available and consult the
macOS documentation for the installed OS version before changing PAM.

## Troubleshooting

- If the command says it cannot run the askpass program, confirm
  `src/tui_askpass.sh` exists and is executable.
- If the dialog is canceled, rerun the action and authenticate when prompted.
- If authorization fails after accepting the dialog, run the same displayed
  command in Terminal to see whether the command itself reports a separate
  permission or policy error.
