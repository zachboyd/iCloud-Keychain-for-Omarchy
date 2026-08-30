# Apple Keychain passwords in Chromium on Omarchy

Apple ships no iCloud Passwords client for Linux, and its official browser extensions
refuse to run here. This project fills that gap. This guide is the
[Omarchy](https://omarchy.org/)-specific path to autofill, including the parts the main
[README](README.md) doesn't cover: Chromium's flag-managed extension list, Arch's
socket-activated Docker, and keeping the anisette server alive across reboots.

Roughly 30 minutes, most of it waiting on Apple.

## What you get

Sign in once with your Apple ID and `icp` registers your machine as one of your Apple
devices, joins your iCloud Keychain trust circle, and downloads your passwords into an
encrypted store on disk. A browser extension autofills from it, the way the Passwords
app does on a Mac.

| Capability | Status |
| --- | --- |
| Password autofill in Chromium, Chrome, Brave, Firefox | Works |
| Verification codes (TOTP) from the Passwords app | Works |
| Hide My Email addresses | Works |
| Saving or changing passwords from Linux | Read-only — create new logins on an Apple device |
| Passkeys | Not supported |
| Advanced Data Protection accounts | Untested by the author |

Your passwords are a snapshot, refreshed automatically when it's more than six hours old.
Nothing is written back to your Apple account, and nothing leaves your machine except the
Apple authentication traffic itself.

## Read this before you start

> [!CAUTION]
> Joining the keychain requires **your device passcode or iCloud Security Code**. Roughly
> **10 wrong entries permanently destroys your keychain escrow record** — not recoverable
> by you, and not by Apple Support.
>
> One correct entry is completely safe. Know the passcode before you begin, and if the
> step fails, stop and diagnose rather than retrying blind.

Two more things worth weighing honestly. This is an unofficial reverse-engineering
project, not affiliated with Apple; the author states it was largely AI-written with
human review and tested against their own account. And it will be handling your entire
credential vault — so read the auth and crypto paths yourself before trusting it, or try
it against a secondary Apple ID first.

The code is small enough to actually audit: about 5,000 lines, and the only hosts it
contacts are `gsa.apple.com`, `idmsa.apple.com`, `setup.icloud.com`,
`gateway.icloud.com`, `www.icloud.com`, and your local anisette server. Verify that
yourself:

```bash
grep -rhoE 'https?://[a-zA-Z0-9._~:/?#@!$&*+,;=%-]+' icp/ \
  | sed -E 's#(https?://[^/]+).*#\1#' | sort -u
```

## What you need

- **docker** — for the anisette server. `omarchy pkg add docker` if you don't have it,
  then `sudo usermod -aG docker $USER` and log back in.
- **python 3.10+** — already on Omarchy. Tested working on 3.14.
- **An Apple device** — to receive the 2FA code, and whose passcode you know.

## 1. Start the anisette server

Apple's sign-in requires a piece of machine data that only Apple's own software can
produce. The anisette server generates it locally — nothing about your account passes
through it.

```bash
docker run -d --restart=always --name anisette \
  -p 6969:6969 dadoum/anisette-v3-server:latest
```

It takes a few seconds to provision itself. Confirm it's serving real data before
continuing — you want `X-Apple-I-MD` in the response:

```bash
curl -s http://localhost:6969/ | head -c 200
```

## 2. Install icp

Pick a permanent home for it. The extension's identity is derived from this path, so
**moving the directory later means redoing step 5**.

```bash
git clone https://github.com/EttienneM/iCloud-Keychain-for-Omarchy.git ~/Code/icloud-keychain
cd ~/Code/icloud-keychain
python3 -m venv .venv && .venv/bin/pip install -e .
source .venv/bin/activate
```

## 3. Sign in and join the keychain

This is the step with the passcode prompt in it.

```bash
icp login --debug
```

You'll be asked for your Apple ID, your password, a 2FA code sent to your trusted
devices, then which device's escrow bottle to use, and finally that device's passcode.
`--debug` writes a redacted transcript to `~/.config/icp/` — secrets are replaced by
their lengths, so it's safe to share if you need help.

> [!CAUTION]
> Enter the passcode once, carefully. If it fails, **stop** — post the redacted
> transcript as an issue rather than spending another of your ~10 attempts.

Enter the 2FA code promptly; codes expire, and a stale one produces confusing downstream
errors. On success you'll see the credential count:

```
Joined the keychain. Synced 1837 credential(s).
```

You won't be asked for the passcode again, and future logins won't re-prompt for 2FA —
your device is now trusted and its identity is stable.

## 4. Work out the extension ID

Chromium derives the ID of an unpacked extension deterministically from its absolute
path, so you can compute it now rather than loading the extension first and reading it
back. That's what lets the remaining steps happen in one pass.

```bash
python3 -c "
import hashlib,sys
h=hashlib.sha256(sys.argv[1].encode()).hexdigest()[:32]
print(''.join(chr(ord('a')+int(c,16)) for c in h))
" "$(realpath extension)"
```

Keep that string — it's yours alone, because it depends on your path.

## 5. Connect the native host

The extension holds no passwords. It talks over Chromium's native-messaging channel to a
local process that reads the encrypted vault, so credentials never live in the browser's
storage.

```bash
host/install.sh <YOUR_EXTENSION_ID>
```

This writes a manifest into every browser config directory it finds. Verify the host
answers before involving the browser at all — this is the single most useful debugging
step in the whole process:

```bash
python3 - <<'PY'
import json, struct, subprocess
m = json.dumps({"cmd": "ping"})
p = subprocess.run(["host/icp-host.sh"],
                   input=struct.pack("<I", len(m)) + m.encode(),
                   capture_output=True)
n = struct.unpack("<I", p.stdout[:4])[0]
print(json.loads(p.stdout[4:4+n]))
PY
```

A healthy response looks like `{'ok': True, 'count': 1837}`. If you get a count, the
entire backend works and any remaining problem is browser-side.

## 6. Load the extension the Omarchy way

The main README says to use Developer mode and *Load unpacked*. On Omarchy there's a
better route: Chromium's launch flags live in `~/.config/chromium-flags.conf`, which
already carries a `--load-extension` list for Omarchy's own extensions. Adding yours
there means no permanent Developer-mode nag, and the extension survives profile resets.

```bash
# back it up first
cp ~/.config/chromium-flags.conf ~/.config/chromium-flags.conf.bak.$(date +%s)

# append to the existing list
sed -i "s|^--load-extension=\(.*\)$|--load-extension=\1,$HOME/Code/icloud-keychain/extension|" \
  ~/.config/chromium-flags.conf
```

Omarchy's update migrations *append* to this list with `sed` rather than overwriting it,
so your entry survives updates. The one command that will reset it is
`omarchy refresh chromium`, which backs the file up first.

Flags only apply at launch, so quit Chromium completely — every window, not just the last
one — and start it again. Then check `chrome://extensions`: **Apple Passwords** should be
listed with the ID you computed in step 4. If the ID differs, re-run `host/install.sh`
with the real one.

## 7. Survive a reboot

On Arch, and therefore Omarchy, `docker.service` is socket-activated and disabled at
boot. That means `--restart=always` won't bring anisette back after a reboot until
something touches the Docker socket.

You could `sudo systemctl enable docker`, but that runs a rootful daemon at every boot
for a container you only need while you're browsing. A user unit expresses the actual
requirement better, needs no sudo, and still gets the daemon lazily — because
`docker start` trips the socket activation itself.

```bash
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/anisette.service <<'EOF'
[Unit]
Description=Anisette server for icp (iCloud Keychain on Linux)
After=graphical-session.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/bin/docker start anisette
ExecStartPost=/usr/bin/bash -c 'for i in $(seq 1 30); do curl -sf http://localhost:6969/ 2>/dev/null | grep -q X-Apple-I-MD && exit 0; sleep 1; done; exit 1'
ExecStop=/usr/bin/docker stop anisette

[Install]
WantedBy=default.target
EOF

systemctl --user daemon-reload
systemctl --user enable --now anisette.service
```

The `ExecStartPost` gate matters: provisioning takes several seconds, and without it
systemd reports the unit active while anisette is still returning nothing — so a sync
firing at login fails for no visible reason.

Test it honestly, by making it actually recover something:

```bash
docker stop anisette
systemctl --user start anisette
systemctl --user is-active anisette   # active
```

## Done

Click any username or password field and an **iCloud Passwords** dropdown appears with
matching logins. On a two-factor field it offers the current code instead, regenerated at
the moment you click so it's never stale. `icp show` browses everything from the terminal
— type to filter, <kbd>Enter</kbd> reveals, <kbd>Esc</kbd> quits.

## Optional: the bar widget

`omarchy/install.sh` adds a Quickshell bar widget so the keychain lives in your bar
instead of a terminal. Run it after `icp login` has succeeded — the widget presents the
vault, it does not create it.

```bash
omarchy/install.sh
```

A key icon appears in the bar. Clicking it opens a panel with:

- **vault state** — logins, verification codes, and how long ago it last synced, with a
  pill that turns urgent when Apple needs you
- **Sync now**, **Re-authenticate**, and **Hide My Email** buttons, always in reach
- **search** over your logins. The panel stays compact until you type: results appear
  only for a query, and a matching **verification code** shows inline on its row with a
  live countdown, using that credential's own period and rollover second rather than
  assuming 30 seconds
- **click a result to expand it**, then copy the **username**, **password**, or **code**
  individually rather than getting whichever field the row decided to give you

The installer also adds a systemd user timer that syncs every four hours. That matters
for more than freshness: it keeps the vault under the 6-hour staleness threshold, so the
browser extension's own auto-sync never fires. Sync becomes scheduled and predictable
instead of a side effect of the extension pinging the native host — which is what
produces a burst of Apple sign-in prompts when a token has quietly expired.

Two deliberate design choices worth knowing:

- **Passwords are never displayed and never enter the shell process.** Copying runs
  `icp copy | wl-copy` as a subprocess whose stdout the widget does not read.
- **Authentication happens in a real terminal**, not a QML text field. The button opens a
  floating terminal running `icp login`; piping credentials through the shell process
  would be a worse security posture for a cosmetic gain.

Bind it to a key if you like:

```
omarchy-shell icloud.keychain toggle
```

## When something breaks

### "Enter the correct password" — but the password is right

An error like `ec=-22406 em='Enter the correct password for this Apple Account.'` after
you've already entered a 2FA code does *not* mean your password is wrong. SRP
authentication runs twice, and you only reach the 2FA prompt if the first round already
succeeded — which is impossible with a bad password. The failure is the
re-authentication afterwards.

Do not retry repeatedly; each attempt counts against Apple's sign-in limits and can lock
the account. Check the account at appleid.apple.com from another device, make sure you're
entering the 2FA code quickly, and see
[upstream issue #6](https://github.com/Sank6/iCloud-Keychain-for-Linux/issues/6), which
tracks the misleading message and the unchecked 2FA validation behind it. This fork
carries a patch that surfaces Apple's real error instead.

### Hide My Email fails with HTTP 409

Harmless, and unrelated to your passwords — Hide My Email uses a separate web-auth
surface with its own 2FA prompt. Usually it means a stale code. Run `icp show` and enter
a fresh one.

### The dropdown never appears

Run the `ping` check from step 5. If it returns a count, the vault and host are fine and
the problem is the extension — most often an ID mismatch between `chrome://extensions`
and the native host manifest in
`~/.config/chromium/NativeMessagingHosts/org.icp.native.json`.

### Passwords are stale

`icp sync` forces a refresh. If it can't reach Apple, check anisette is up:
`systemctl --user status anisette`.

## Backing it out

```bash
icp logout --wipe-device              # forget the device too
systemctl --user disable --now anisette
docker rm -f anisette
rm -rf ~/.config/icp
rm ~/.config/chromium/NativeMessagingHosts/org.icp.native.json
```

Then remove your path from `--load-extension` in `~/.config/chromium-flags.conf`, or
restore the backup you made in step 6. Removing the device from your Apple account is
done from any Apple device's account settings.

---

Credit where it's due: this is a fork of
[Sank6/iCloud-Keychain-for-Linux](https://github.com/Sank6/iCloud-Keychain-for-Linux),
which builds on JJTech's GrandSlam work, OpenBubbles/rustpush, Apple's open-source
Security code, and the SideStore ecosystem's anisette server. The project's
[RESEARCH.md](RESEARCH.md) is an unusually good writeup of how iCloud Keychain sync
actually works, and worth reading on its own.

Unofficial and not affiliated with Apple.
