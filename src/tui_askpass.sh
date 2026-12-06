#!/bin/sh
# sudo -A helper for TUI actions. The password is written only to stdout for
# sudo to read; this script never stores it or includes it in a process argument.
exec /usr/bin/osascript -e 'text returned of (display dialog "Enter your macOS administrator password to continue." default answer "" with hidden answer buttons {"Cancel", "Continue"} default button "Continue" with title "msp")'
