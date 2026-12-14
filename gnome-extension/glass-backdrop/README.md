# Glass Backdrop GNOME Shell Extension (Optional)

Optional GNOME Shell 46 companion extension providing window-scoped backdrop capture and live compositor blur (with Blur my Shell) for **Linux Desktop Widgets** (`linux-desktop-widgets`).

Without this extension, desktop widgets and menus automatically fall back to translucent Liquid Glass rendering with no extra setup required.

## Install

```bash
TARGET="$HOME/.local/share/gnome-shell/extensions/crosspet-glass-backdrop@linreburn.local"
mkdir -p "$TARGET"
cp -r gnome-extension/glass-backdrop/* "$TARGET/"
gnome-extensions enable crosspet-glass-backdrop@linreburn.local
```

> Note: The extension UUID (`crosspet-glass-backdrop@linreburn.local`) and D-Bus interface (`local.linreburn.MenuBackdrop` at `/local/linreburn/CrossPetBackdrop`) are preserved for compatibility with existing GNOME Shell installations. A fresh GNOME login may be needed the first time GNOME Shell discovers a newly copied extension.
