# Email checker on a free cloud server

Runs `engine/email_validate.py --serve` 24x7 on a Linux server, so Admin > Email check works while the PC is off.
Only the email checker runs there (2 Python packages, no browser). Collect / Google jobs stay on the PC: Google
blocks cloud server addresses quickly. The PC worker may run at the same time: two email checkers never take the
same job.

## 1. Server (Oracle Cloud "Always Free")

1. Make an account at oracle.com/cloud/free. Pick a home region near you (Sydney / Melbourne): it cannot be changed.
2. Compute > Instances > Create instance: image **Ubuntu 24.04**, shape **VM.Standard.E2.1.Micro** (Always
   Free-eligible), SSH keys: **Generate a key pair** and download the private key.
3. Note the instance's public IP. Leave only port 22 (SSH) open.

## 2. Connect (Git Bash on the PC)

```
chmod 600 ~/Downloads/ssh-key-*.key
ssh -i ~/Downloads/ssh-key-*.key ubuntu@PUBLIC_IP
```

## 3. Set up (on the server)

```
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/Junaidclaude/Businessenrich.git
cd Businessenrich
bash engine/deploy/setup_server.sh        # 1st run: makes engine/.env and stops
nano engine/.env                          # paste SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, SUPABASE_DB_URL
bash engine/deploy/setup_server.sh        # 2nd run: checks and starts the service
```

A private repo asks for a GitHub user name and password at `git clone`: use a GitHub token (Settings > Developer
settings > Personal access tokens, read access to this repo only) as the password.

## Every day

| what | command (on the server) |
|---|---|
| logs | `journalctl -u email-checker -f` |
| stop / start | `sudo systemctl stop email-checker` / `sudo systemctl start email-checker` |
| new code | `cd ~/Businessenrich && git pull && sudo systemctl restart email-checker` |

`engine/.env` holds the service-role key (full database access): it stays on the server only (chmod 600), and the
SSH private key is never shared.

## Mailbox check (SMTP) on the server

The point of a server is a clean IP: from the home PC most mail servers refuse the mailbox question (the home IP is
on the Spamhaus PBL, a list of home / dynamic IPs), so the PC asks only Google's servers.

1. Before you pick a provider, ask: is **outgoing port 25** open, and can I set the **reverse DNS (PTR)** of the IP?
   Many clouds block port 25 by default (Oracle Cloud included; it can be unblocked on request).
2. DNS of your domain: an A record `mail.yourdomain.com -> server IP`, and the provider's PTR `server IP ->
   mail.yourdomain.com`.
3. In the server's `engine/.env`: `EMAIL_SMTP_CHECK=on`, `EMAIL_CHECK_HELO=mail.yourdomain.com`,
   `EMAIL_CHECK_FROM=` a real mailbox of yours.
4. `.venv/bin/python engine/email_validate.py --check`: the **IP self test** must say `ok`. Only then add
   `EMAIL_SMTP_PROVIDERS=all` and restart the service.
5. Then stop the email checker on the PC (or leave `EMAIL_SMTP_CHECK` off there): two checkers take turns on the
   website's jobs, and the PC one would answer "not probed from this IP" for every non-Google domain.

## Relay: the PC checker asks the mail servers from another host (no VPS needed)

When this PC cannot use port 25, but a host you have shell access to can (e.g. cPanel hosting with Terminal:
test `python3 -c "import socket;print(socket.create_connection(('gmail-smtp-in.l.google.com',25),10).recv(99))"`):

1. Upload `engine/email_smtp.py` to `~/relay/email_smtp.py` on that host (cPanel File Manager). Upload it again after
   every change to that file.
2. On the PC: `ssh-keygen -t ed25519 -f %USERPROFILE%\.ssh\relay_key -N ""`
3. On the host (Terminal), allow that key to run ONLY the relay (one line):
   `echo 'command="python3 ~/relay/email_smtp.py --relay",no-port-forwarding,no-X11-forwarding,no-agent-forwarding,no-pty ssh-ed25519 AAAA... relay' >> ~/.ssh/authorized_keys`
4. engine/.env: `EMAIL_SMTP_RELAY=user@host` and `EMAIL_SMTP_RELAY_KEY=~/.ssh/relay_key`. HELO becomes the host's own
   name (its reverse DNS), every provider is asked (EMAIL_SMTP_PROVIDERS=all unless set).
5. `python email_validate.py --check`: the IP self test must say ok. Restart the email checker.

Only the SMTP talk runs there (one SSH call per domain); the database password stays on the PC. On shared hosting
keep it to checks you start yourself (EMAIL_SMTP_BULK=off): the IP is shared with other sites.
