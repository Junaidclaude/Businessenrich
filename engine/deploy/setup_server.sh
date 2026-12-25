#!/usr/bin/env bash
# Sets up the BusinessEnrich EMAIL CHECKER on a Linux server (Ubuntu / Debian), e.g. an Oracle Cloud "Always Free" VM.
# Run it from the cloned repo, as the normal user (it asks for sudo when needed). Safe to run again.
#
#   git clone https://github.com/Junaidclaude/Businessenrich.git && cd Businessenrich
#   bash engine/deploy/setup_server.sh
#
# 1st run: installs Python + packages, makes engine/.env with empty values and STOPS: fill them in, run it again.
# 2nd run: checks the setup (DNS, tables) and starts the email checker as a service (24x7, again after a reboot).
# Only the email checker runs here (2 packages, no browser). Collect / Google jobs stay on the PC.
# Secrets live only in engine/.env on this server (chmod 600); this script never prints them.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENVF="$REPO/engine/.env"
SERVICE=/etc/systemd/system/email-checker.service
RUN_USER="$(id -un)"

say() { printf '\n== %s\n' "$*"; }

if [ "$RUN_USER" = "root" ]; then
  echo "Run this as your normal user (for example ubuntu), not as root: it uses sudo by itself." >&2
  exit 1
fi

say "1. system packages (python3-venv, git)"
if ! command -v python3 >/dev/null || ! python3 -m venv --help >/dev/null 2>&1 || ! command -v git >/dev/null; then
  sudo apt-get update -y
  sudo apt-get install -y python3 python3-venv git
fi
python3 --version

say "2. Python environment ($REPO/.venv) + packages"
[ -x "$REPO/.venv/bin/python" ] || python3 -m venv "$REPO/.venv"
"$REPO/.venv/bin/pip" install --quiet --upgrade pip
"$REPO/.venv/bin/pip" install --quiet "psycopg[binary]" requests
echo "ok"

say "3. secrets file engine/.env"
if [ ! -f "$ENVF" ]; then
  umask 077
  cat > "$ENVF" <<'EOF'
# BusinessEnrich engine settings on this server. Copy the values from engine/.env on your PC.
# Never commit this file, never share it.
SUPABASE_URL=
SUPABASE_SERVICE_ROLE_KEY=
SUPABASE_DB_URL=
# mailbox check API (optional): QuickEmailVerification key
EMAIL_QEV_KEY=
# DNS servers for the mail server lookups
EMAIL_DNS_SERVERS=1.1.1.1,8.8.8.8
EOF
  chmod 600 "$ENVF"
  echo "made $ENVF with empty values."
  echo "Fill it in:   nano $ENVF"
  echo "then run this script again:   bash engine/deploy/setup_server.sh"
  exit 0
fi
chmod 600 "$ENVF"
missing=""
for k in SUPABASE_URL SUPABASE_SERVICE_ROLE_KEY SUPABASE_DB_URL; do
  grep -Eq "^${k}=.+" "$ENVF" || missing="$missing $k"
done
if [ -n "$missing" ]; then
  echo "engine/.env still has no value for:$missing"
  echo "Fill it in:   nano $ENVF      then run this script again."
  exit 1
fi
grep -q "^EMAIL_DNS_SERVERS=" "$ENVF" || echo "EMAIL_DNS_SERVERS=1.1.1.1,8.8.8.8" >> "$ENVF"
echo "ok (values are not shown)"

say "4. setup check (DNS, port 25, tables; changes nothing)"
cd "$REPO/engine"
"$REPO/.venv/bin/python" email_validate.py --check

say "5. service email-checker (24x7, starts again after a reboot)"
sed -e "s#__USER__#$RUN_USER#g" -e "s#__REPO__#$REPO#g" "$REPO/engine/deploy/email-checker.service" | sudo tee "$SERVICE" >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable email-checker >/dev/null 2>&1
sudo systemctl restart email-checker
sleep 5
sudo systemctl --no-pager --lines=5 status email-checker || true

say "done"
cat <<EOF
The email checker runs now. Admin > Email check on the website should say "Email checker online" within a minute.
  logs:          journalctl -u email-checker -f
  stop / start:  sudo systemctl stop email-checker   /   sudo systemctl start email-checker
  new code:      cd $REPO && git pull && sudo systemctl restart email-checker
EOF
