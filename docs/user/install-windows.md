# Installing Trusty Track on Windows

This guide walks you through installing Trusty Track on a Windows PC. No terminal or technical knowledge required.

---

## Requirements

- Windows 10 or later (64-bit — almost all PCs made in the last 10 years)
- About 200 MB of free disk space

---

## Step 1 — Download the installer

[Download for Windows](https://github.com/dknowles2/trusty-track/releases/latest/download/TrustyTrack-setup.exe){ .md-button .md-button--primary }

Need an older version? You can find every previous release on the [Trusty Track Releases page](https://github.com/dknowles2/trusty-track/releases/latest).

---

## Step 2 — Run the installer

Double-click the downloaded file to run it.

### If Windows Defender SmartScreen appears

Windows may show a blue pop-up window saying "Windows protected your PC." This happens because Trusty Track is free open-source software and does not pay for a Windows publisher certificate.

To continue:

1. Click **More info**.
2. Click **Run anyway**.

---

## Step 3 — Follow the installer wizard

1. Click **Next** on the welcome screen.
2. Choose an installation folder (the default is fine for most users). Trusty Track installs for **your user account only** and does not ask for an administrator password — useful on a school or church laptop you do not administer.
3. Optionally check **Create a Desktop shortcut**.
4. Click **Install**.
5. Click **Finish** — Trusty Track will launch automatically.

---

## Step 4 — Use Trusty Track

The first time it starts, Windows will ask whether to allow Trusty Track on your network. Click **Allow** — this is what lets audience displays and a second volunteer's laptop connect. (If you click the wrong button, see Troubleshooting below.)

After installation, a **Trusty Track** status window appears. Once it shows **Server is running**, click **Open Trusty Track in Browser** to open **[https://localhost:8000](https://localhost:8000)** (a private address running directly on your PC — no internet connection is needed).

Closing the status window keeps Trusty Track running in the system tray. Click the **TrustyTrack** icon in the system tray to bring the window back at any time.

> [!WARNING]
> **Your browser will warn you the first time**
>
> Trusty Track uses a local security certificate generated on your own PC. Because it is not issued by a commercial company, your browser does not recognize it and shows a warning such as "Your connection is not private."
>
> Follow the steps for your browser to continue:
>
> - **Chrome / Edge:** Click **Advanced** → **Proceed to localhost (unsafe)**.
> - **Firefox:** Click **Advanced…** → **Accept the Risk and Continue**.
>
> Nothing leaves your PC — the certificate is only there so your camera and barcode scanner work, which browsers require a secure connection for.
>
> If this warning is a bigger hassle for your event than losing the camera on a second device, right-click the **TrustyTrack** icon in the system tray (bottom-right corner of your taskbar, near the clock) and turn on **Use Plain HTTP**. See [HTTPS, certificates, and plain HTTP](../reference/roles-and-permissions.md#https-certificates-and-plain-http) for details.

The first time you run Trusty Track, a setup wizard walks you through setting up your organization and track.

---

## What's next?

- Follow the [Getting Started guide](../getting-started.md) to set up your first race.
- Want to connect a projector, TV, or volunteer phone? See [Access & Network](../access-and-network.md).

---

## Starting Trusty Track later

- Double-click the **TrustyTrack** shortcut on your Desktop.
- Or click **Start** → search for **TrustyTrack** → click it.

---

## Quitting Trusty Track

Trusty Track keeps running in the background while open so other devices can stay connected. Closing the status window hides it to the system tray without stopping the server. To quit:

- Click **Quit Trusty Track** in the Trusty Track status window.
- Or right-click the **TrustyTrack** icon in the system tray (bottom-right corner of your taskbar, near the clock) and click **Quit**. If you don't see it, click the small **^** arrow near the clock to show hidden icons.

> [!NOTE]
> Your data is saved automatically. Quitting and reopening the app picks up right where you left off.

---

## Where your data is stored

Trusty Track stores its race data and photos in your user account's app-data folder (`%APPDATA%` is Windows's shortcut for this location):

```
%APPDATA%\TrustyTrack\
```

To open this folder, press **Win+R**, type `%APPDATA%\TrustyTrack`, and press **Enter**.

---

## Updating

To update to a new version:

1. [Download the latest Windows installer](https://github.com/dknowles2/trusty-track/releases/latest/download/TrustyTrack-setup.exe).
2. Quit Trusty Track if it's running (system tray → **Quit**).
3. Run the new installer — it will replace the previous version while keeping your data.

---

## Uninstalling

1. Open **Settings** → **Apps** (or **Add or Remove Programs** on older Windows).
2. Search for **TrustyTrack**.
3. Click **Uninstall** and follow the prompts.

Your data folder (`%APPDATA%\TrustyTrack\`) is not deleted by the uninstaller. Delete it manually if you want to remove all saved data.

---

## Troubleshooting

### Watching the application log

Click **View Logs** in the Trusty Track status window (or right-click the **TrustyTrack** icon in the system tray and choose **View Logs**). This opens a live-updating log window with buttons to copy the log text or reveal the log file in File Explorer if you need to share it for support.

### Other devices cannot reach the app

This usually means the Windows Firewall prompt from Step 4 was dismissed or answered **Don't allow**. To allow Trusty Track:

1. Open **Start** and search for **Allow an app through Windows Firewall**.
2. Click **Change settings**, find **TrustyTrack** in the list, and check the box next to it.
3. Click **OK**.

### "Windows cannot find the file" after install

Make sure the installation completed without errors. Try re-running the installer.

### Clicking "Open Trusty Track in Browser" doesn't open a tab

Go to `https://localhost:8000` in your browser manually — make sure to include **https** (or `http://localhost:8000` if **Use Plain HTTP** is checked).

### Antivirus flags the installer

The installer is safe, but some antivirus software flags apps without a paid publisher certificate. You can:

- Add an exception for the installer file in your antivirus software.
- Download the installer again and check that the file size matches the [Releases page](https://github.com/dknowles2/trusty-track/releases/latest).
- If you are on a locked-down school or work laptop that blocks the installer, ask your IT administrator to allow it or run Trusty Track on a personal laptop instead. (Developers can also [run from source](install-from-source.md).)

### App starts but shows an error page

Another program on your PC may already be using the same network port (`8000`) that Trusty Track needs. Close other web or server apps, or restart your PC, and try opening Trusty Track again.
