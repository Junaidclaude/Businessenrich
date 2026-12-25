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
nano engine/.env                          # paste SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, SUPABASE_DB_URL (+ EMAIL_QEV_KEY)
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
