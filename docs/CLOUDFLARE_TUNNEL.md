# AFPL Kaizen Portal – Open it from anywhere with Cloudflare Tunnel

The portal keeps running on the office server PC. Cloudflare Tunnel gives it a
safe **https://** address (for example `https://kaizen.yourdomain.in`) that works
from any phone or PC, on factory Wi-Fi or mobile data.

- **No router port is opened.** The PC connects *out* to Cloudflare; nobody can connect *in* directly.
- **The data stays on our PC.** Cloudflare only passes the pages through.
- **HTTPS comes free**, so voice typing (the mic) works without the Chrome/Edge policy script.

> Get management / IT approval before putting the portal on the internet.
> It holds company data (parts, machines, sometimes customer details).

---

## What you need

| Item | Notes |
|---|---|
| The server PC where the portal already runs | Must stay ON and connected to the internet |
| Admin rights on that PC | To install the Cloudflare service |
| A free Cloudflare account | Use a company email, e.g. IT's |
| A domain name | About ₹800–1,000 a year, e.g. `afplkaizen.in`. Skip it only for a quick test (step 0). |

---

## Step 0 – Quick test (optional, 2 minutes, no domain needed)

Use this only to see it working. The link changes every time and is not for daily use.

1. Download `cloudflared-windows-amd64.exe` from
   https://github.com/cloudflare/cloudflared/releases/latest and rename it to `cloudflared.exe`.
2. Make sure the portal is running (`start_server.bat`).
3. Open Command Prompt in the folder with `cloudflared.exe` and run:
   ```
   cloudflared.exe tunnel --url http://localhost:5000
   ```
4. It prints a link like `https://random-words.trycloudflare.com`. Open it on your phone (mobile data).
5. Press **Ctrl + C** to stop. The link stops working.

---

## Step 1 – Buy a domain and add it to Cloudflare (only once)

1. Buy a domain from any registrar (GoDaddy, Hostinger, BigRock…), or from Cloudflare directly
   (Dashboard → **Domain Registration** → **Register Domains**). If you buy it at Cloudflare, skip to Step 2.
2. Log in to https://dash.cloudflare.com → **Add a domain** → type the domain → choose the **Free** plan.
3. Cloudflare shows **two nameservers** (like `ana.ns.cloudflare.com`).
   At your registrar, replace the domain's nameservers with these two.
4. Wait until Cloudflare shows the domain as **Active** (usually under 1 hour, at most 24 hours).
   Cloudflare emails you when it is active.

---

## Step 2 – Create the tunnel (only once)

1. In the Cloudflare dashboard open **Zero Trust** (left menu).
   The first time, it asks for a team name and a plan: choose **Free**.
   (It may ask for a payment card to verify the account; the Free plan costs ₹0.)
2. Go to **Networks → Tunnels** → **Create a tunnel**.
3. Choose **Cloudflared** → name it `afpl-kaizen` → **Save tunnel**.
4. Choose environment **Windows**, 64-bit. The page shows:
   - a download link for the **cloudflared installer (.msi)**: download and install it on the server PC;
   - a command like
     `cloudflared.exe service install eyJhIjoi...` (a long token).
5. On the server PC open **Command Prompt as Administrator** (Start → type `cmd` → right-click → *Run as administrator*)
   and paste that command. Press Enter.
   This installs Cloudflare as a **Windows service**: it starts on its own every time the PC starts.
6. Back in the browser, the tunnel shows **Connected / Healthy** at the bottom. Click **Next**.

> Keep the token secret, like a password. Anyone who has it can run our tunnel.

---

## Step 3 – Point the web address to the portal

On the **Public Hostname** page of the tunnel:

| Field | Value |
|---|---|
| Subdomain | `kaizen` |
| Domain | your domain (pick from the list) |
| Path | leave empty |
| Service – Type | `HTTP` |
| Service – URL | `localhost:5000` |

Click **Save hostname**.

Test: on a phone using **mobile data** open `https://kaizen.yourdomain.in` → the login page should appear.

---

## Step 4 – Make sure the portal itself always runs

The tunnel is only the road; the portal must be running at the end of it.

1. Set the portal to start automatically – see **SETUP_GUIDE.md → Step 7**.
2. Windows **Settings → System → Power**: set *Sleep* to **Never** when plugged in.
3. Start the portal **once only**. If you double-click `start_server.bat` and it says
   "ALREADY RUNNING", it is already up – just close that new window.
4. After Windows Update restarts the PC, check that both are back:
   - portal: open `http://localhost:5000` on the server PC;
   - tunnel: Zero Trust → Networks → Tunnels shows **Healthy**.

---

## Step 5 – Security settings (recommended)

1. **Strong passwords** for every login, especially Admin and HODs. The login page is now on the internet.
2. **Keep port 5000 closed to the internet.** Do not forward any port on the router – the tunnel does not need it.
   Windows Firewall should allow port 5000 only on the *Private* (office) network, as in SETUP_GUIDE Step 5.
3. **Slow down password guessing (optional):** Cloudflare dashboard → your domain → **Security → WAF → Rate limiting rules**
   → one free rule: URI path contains `/login`, more than **10 requests per 1 minute** from the same IP → **Block** for 10 minutes.
   (The portal already locks an account after 5 wrong passwords.)
4. **Allow only India (optional):** Security → WAF → Custom rules → *Country* **does not equal** India → **Block**.
   Do not do this if staff travel abroad or overseas customers need access.
5. Do not tell people the address outside the company.

---

## Step 6 – Tell the users

- New address: `https://kaizen.yourdomain.in` – works in the factory and outside.
- The old LAN address `http://<server-IP>:5000` still works inside the factory.
- On the **https** address the mic (voice typing) works without any browser setting.
- Ask them to save it on the phone home screen: Chrome menu ⋮ → **Add to Home screen**.

---

## Daily checks / problems

| Problem | What to do |
|---|---|
| Page says **Error 1033** or "tunnel error" | The tunnel service is stopped: on the server PC open `services.msc` → **Cloudflared agent** → Start. Check the PC has internet. |
| Page says **Error 502 / Bad gateway** | The tunnel works but the portal is not running: start `start_server.bat`. |
| Works on LAN but not outside | Check Zero Trust → Tunnels shows Healthy, and the hostname points to `localhost:5000`. |
| A big Excel import stops with **Error 524** | Cloudflare waits only 100 seconds for one page. Do very large imports on the LAN address instead. |
| Need to stop outside access quickly | Zero Trust → Networks → Tunnels → `afpl-kaizen` → delete the public hostname (or stop the Cloudflared service). LAN access keeps working. |

---

## Good to know

- **Cost:** tunnel and Cloudflare Free plan ₹0; only the domain is paid (yearly renewal – set a reminder).
- **Uploads:** Cloudflare Free allows up to 100 MB per request; the portal's limit is 12 MB, so photos are fine.
- **Audit log IP:** visits through the tunnel are recorded in the audit log with IP `127.0.0.1`
  (the tunnel), not the user's real IP. The user name is still recorded correctly.
- **Backups:** still needed – schedule `backup_daily.bat` and keep a copy off this PC (SETUP_GUIDE → Daily backup).
