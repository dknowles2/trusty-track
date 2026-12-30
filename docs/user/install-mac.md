# Installing Trusty Track on macOS

This guide walks you through installing Trusty Track on a Mac. No terminal or technical knowledge required.

---

## Requirements

- macOS 12 (Monterey) or later
- About 200 MB of free disk space

---

## Step 1 — Download the installer

[Download for macOS](https://github.com/dknowles2/trusty-track/releases/latest/download/TrustyTrack-mac.dmg){ .md-button .md-button--primary }

Need an older version? You can find every previous release on the [Trusty Track Releases page](https://github.com/dknowles2/trusty-track/releases/latest).

---

## Step 2 — Install the app

1. Open the downloaded installer file (`TrustyTrack-mac.dmg`) by double-clicking it in your **Downloads** folder.
2. A window appears showing the Trusty Track icon and an **Applications** folder shortcut.
3. Drag the **TrustyTrack** icon onto the **Applications** folder.
4. Wait for the copy to finish, then click the **Eject** button (⏏) next to TrustyTrack in Finder's sidebar (or press **⌘E**).

---

## Step 3 — Open Trusty Track

Open your **Applications** folder (click **Go → Applications** in the Finder menu bar), then double-click **TrustyTrack**.

The first time you open it, macOS may ask you to confirm that you want to open an app downloaded from the Internet — click **Open**.

If macOS blocks the app with a security warning (which can happen with older versions), see [If macOS blocks the app with a security warning](#if-macos-blocks-the-app-with-a-security-warning) under Troubleshooting.

---

## Step 4 — Use Trusty Track

After opening the app, a **Trusty Track** status window appears showing that the server is starting, and your browser opens automatically to **[https://localhost:8000](https://localhost:8000)**. This is a private address running directly on your Mac — no internet connection is needed. If your browser does not open within 30 seconds, click **Open Trusty Track in Browser** in the status window (or go to that address manually).

Closing the status window keeps Trusty Track running in the menu bar. Click the **TrustyTrack** icon in your Dock or menu bar to bring the window back at any time.

> [!WARNING]
> **Your browser will warn you the first time**
>
> Trusty Track uses a local security certificate generated on your own Mac. Because it is not issued by a commercial company, your browser does not recognize it and shows a warning such as "This Connection Is Not Private" or "Your connection is not private."
>
> Follow the steps for your browser to continue:
>
> - **Safari:** Click **Show Details** → **visit this website** → **Visit Website**.
> - **Chrome / Edge:** Click **Advanced** → **Proceed to localhost (unsafe)**.
> - **Firefox:** Click **Advanced…** → **Accept the Risk and Continue**.
>
> Nothing leaves your Mac — the certificate is only there so your camera and barcode scanner work, which browsers require a secure connection for.
>
> If this warning is a bigger hassle for your event than losing the camera on a second device, click the **TrustyTrack** icon in the menu bar (top of the screen, near the clock) and turn on **Use Plain HTTP**. See [HTTPS, certificates, and plain HTTP](../reference/roles-and-permissions.md#https-certificates-and-plain-http) for details.

The first time you run Trusty Track, a setup wizard walks you through setting up your organization and track.

---

## What's next?

- Follow the [Getting Started guide](../getting-started.md) to set up your first race.
- Want to connect a projector, TV, or volunteer phone? See [Access & Network](../access-and-network.md).

---

## Quitting Trusty Track

Trusty Track keeps running while open so other devices can stay connected. Closing the status window hides it to the menu bar without stopping the server. To quit it:

- Click **Quit** in the Trusty Track status window.
- Or click the **TrustyTrack** icon in the menu bar (top of your screen, near the clock) and choose **Quit**.
- Or right-click the **TrustyTrack** icon in your Dock and choose **Quit**.
- Or press **⌘Q** while the app is active.

> [!NOTE]
> Your data is saved automatically. Quitting and reopening the app picks up right where you left off.

---

## Where your data is stored

Trusty Track stores its race data and photos in:

```
~/Library/Application Support/TrustyTrack/
```

To open this folder, click **Finder** (the smiley-face icon in your Dock), press **⌘⇧G**, paste that path, and press **Return**.

---

## Updating

To update to a new version:

1. [Download the latest macOS installer](https://github.com/dknowles2/trusty-track/releases/latest/download/TrustyTrack-mac.dmg).
2. Quit Trusty Track if it's running.
3. Open the downloaded file and drag **TrustyTrack** to **Applications**, replacing the older version.

Your race data and photos are kept automatically.

---

## Uninstalling

1. Quit Trusty Track if it's running.
2. Open your **Applications** folder and drag **TrustyTrack** to the Trash.

Your race data folder (`~/Library/Application Support/TrustyTrack/`) is kept in case you reinstall later. To remove all saved data as well, open that folder in Finder (click Finder, press **⌘⇧G**, paste `~/Library/Application Support/`, and press **Return**) and drag the **TrustyTrack** folder to the Trash.

---

## Troubleshooting

### Watching the application log

Click the **TrustyTrack** icon in the menu bar (top of the screen, near the clock) and choose **View Logs**. This opens a window showing live status messages from the app, which can help you or a supporter see what happened if something goes wrong.

### App bounces in the Dock and doesn't open

The app may be failing to start. Try:

1. Press **⌘Space** to open Spotlight, type **Terminal**, and press **Return**.
2. Paste this command and press **Return**: `/Applications/TrustyTrack.app/Contents/MacOS/TrustyTrack`
3. Look for error messages in the output.

### Browser doesn't open automatically

Go to `https://localhost:8000` in your browser manually — make sure to include **https**.

### App crashes on startup

> [!WARNING]
> Deleting the data folder erases all of your saved races, racers, and photos. Only do this if you are setting up for the first time and have no data to keep.

1. Quit Trusty Track.
2. Click **Finder**, press **⌘⇧G**, paste `~/Library/Application Support/`, and press **Return**.
3. Drag the **TrustyTrack** folder to the Trash.
4. Open Trusty Track again.

### If macOS blocks the app with a security warning

Current releases (v1.4.1 and later) are signed and approved by Apple, so the easiest fix is to [download the latest macOS installer](https://github.com/dknowles2/trusty-track/releases/latest/download/TrustyTrack-mac.dmg) and replace the older copy in **Applications**.

If you are opening an older release (before v1.4.1), macOS may show a message like "TrustyTrack can't be opened because it is from an unidentified developer" or "Apple could not verify TrustyTrack is free of malware."

How to open an older release depends on your macOS version — check the Apple menu → **About This Mac** if you're not sure which version you have.

**macOS 12 (Monterey) through 14 (Sonoma):**

1. **Right-click** (or Control-click) on **TrustyTrack** in **Applications**.
2. Click **Open** from the menu.
3. Click **Open** again in the dialog that appears.

**macOS 15 (Sequoia) and later:**

Sequoia removed the right-click option, so use System Settings instead:

1. Try to open **TrustyTrack** and dismiss the warning.
2. Open **System Settings**.
3. Go to **Privacy & Security**, then scroll down to the **Security** section.
4. Next to the message about TrustyTrack, click **Open Anyway**.
5. Confirm in the dialog that appears, and enter your admin password if asked.

You only need to do this the first time you open the app.

### If macOS says the app is "damaged"

If the message is **"TrustyTrack is damaged and can't be opened. You should move it to the Trash"**, the app is not actually damaged and nothing is wrong with your download. Version 1.1.1 triggers this refusal in macOS, and it has no **Open Anyway** button, so the steps above will not help.

Later versions do not have this problem, so the easiest fix is to [download the latest macOS installer](https://github.com/dknowles2/trusty-track/releases/latest/download/TrustyTrack-mac.dmg) and replace the older copy in **Applications**.

To keep the copy you have, open **Terminal** (press **⌘Space**, type **Terminal**, and press **Return**) and paste this line, then press **Return**:

```bash
xattr -dr com.apple.quarantine /Applications/TrustyTrack.app
```

That clears the "downloaded from the internet" flag macOS attaches to the app. You may be asked for your Mac password. Open the app normally afterward.
