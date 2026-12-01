#!/usr/bin/env bash
# One-shot, re-runnable setup of erp.sibbc.org on the existing ~/helpdesk-bench.
# Run as theiox in an interactive terminal:   bash ~/helpdesk-admin/erp/setup-erp-site.sh
#
# You will be asked for: your sudo password (by sudo), and a NEW Administrator password for
# the site (by bench). Nothing else is typed. The temporary MariaDB installer password is
# random, never displayed, and the account is dropped as soon as the site exists.
#
# Touches only: database `erpservicedesk`, sites/erp.sibbc.org, /etc/nginx/conf.d/erp-sibbc.conf,
# the erp.sibbc.org certificate and (only if you answer y) /etc/sudoers.d/theiox-helpdesk-restart.
# Does not restart helpdesk-bench and does not touch other sites or nginx files.
set -euo pipefail

SITE=erp.sibbc.org
DB=erpservicedesk
INSTALLER=erp_installer
BENCH=$HOME/helpdesk-bench
ADMIN_DIR=$HOME/helpdesk-admin/erp
NGINX_CONF=/etc/nginx/conf.d/erp-sibbc.conf
export PATH=$HOME/.nvm/versions/node/v22.23.2/bin:$HOME/.local/bin:$PATH

step() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
ok()   { printf '\033[32m    ok:\033[0m %s\n' "$*"; }
die()  { printf '\033[31m    error:\033[0m %s\n' "$*" >&2; exit 1; }

drop_installer() {
	sudo mariadb -e "DROP USER IF EXISTS '${INSTALLER}'@'localhost'" && ok "temporary DB account removed" \
		|| printf '\033[31m    WARNING:\033[0m could not drop %s; run: sudo mariadb -e "DROP USER %s@localhost"\n' "$INSTALLER" "$INSTALLER" >&2
}

step "Preflight"
[[ -t 0 ]] || die "run this in an interactive terminal"
[[ $(whoami) == theiox ]] || die "run as theiox"
getent hosts "$SITE" | grep -q 14.98.31.75 || die "DNS for $SITE does not point to 14.98.31.75 yet"
[[ -d $BENCH/apps/sibbc_servicedesk ]] || die "sibbc_servicedesk is not in $BENCH/apps"
for f in 02-nginx-erp.sibbc.org.conf 02b-nginx-erp.sibbc.org-tls.conf 03-sudoers-helpdesk-restart; do
	[[ -f $ADMIN_DIR/$f ]] || die "missing $ADMIN_DIR/$f"
done
ok "DNS, app and admin files present"
sudo -v || die "sudo authentication failed"
ok "sudo authorised"

# ---------------------------------------------------------------- site
step "Site $SITE"
if [[ -d $BENCH/sites/$SITE ]]; then
	ok "site already exists, skipping creation"
else
	if sudo mariadb -N -e "SHOW DATABASES LIKE '${DB}'" | grep -q .; then
		die "database ${DB} already exists but the site folder does not; inspect manually"
	fi
	TMP_PW=$(openssl rand -hex 24)
	trap drop_installer EXIT
	sudo mariadb <<SQL
CREATE USER IF NOT EXISTS '${INSTALLER}'@'localhost' IDENTIFIED BY '${TMP_PW}';
GRANT ALL PRIVILEGES ON \`${DB}\`.* TO '${INSTALLER}'@'localhost' WITH GRANT OPTION;
GRANT CREATE USER, RELOAD ON *.* TO '${INSTALLER}'@'localhost';
SQL
	ok "temporary DB account created (limited to ${DB})"
	echo "    bench will now ask you to set the site's Administrator password."
	cd "$BENCH"
	bench new-site "$SITE" \
		--db-name "$DB" \
		--db-root-username "$INSTALLER" \
		--db-root-password "$TMP_PW" \
		--install-app telephony --install-app helpdesk
	unset TMP_PW
	drop_installer
	trap - EXIT
fi

cd "$BENCH"
if bench --site "$SITE" list-apps 2>/dev/null | grep -q '^sibbc_servicedesk'; then
	ok "sibbc_servicedesk already installed"
else
	bench --site "$SITE" install-app sibbc_servicedesk
	ok "sibbc_servicedesk installed"
fi
bench --site "$SITE" set-config developer_mode 1 >/dev/null
bench --site "$SITE" set-config host_name "https://$SITE" >/dev/null
# without this, generated links (invitations, password resets, e-mails) carry the bench's
# internal port (https://erp.sibbc.org:8001) and fail with ERR_SSL_PROTOCOL_ERROR
bench --site "$SITE" set-config webserver_port 0 --parse >/dev/null
chmod 600 "sites/$SITE/site_config.json"
ok "site config secured"

# ---------------------------------------------------------------- nginx + TLS
step "nginx (HTTP + ACME)"
if [[ -f /etc/letsencrypt/live/$SITE/fullchain.pem ]]; then
	ok "certificate already present, skipping HTTP-only phase"
else
	sudo cp "$ADMIN_DIR/02-nginx-erp.sibbc.org.conf" "$NGINX_CONF"
	if ! sudo nginx -t; then
		sudo rm -f "$NGINX_CONF"
		die "nginx config test failed; removed $NGINX_CONF, existing sites unaffected"
	fi
	sudo systemctl reload nginx
	ok "HTTP vhost live"

	step "Certificate"
	sudo certbot certonly --webroot -w /var/www/certbot -d "$SITE" --non-interactive --keep-until-expiring
	ok "certificate issued"
fi

step "nginx (HTTPS)"
sudo cp "$ADMIN_DIR/02b-nginx-erp.sibbc.org-tls.conf" "$NGINX_CONF"
if ! sudo nginx -t; then
	sudo cp "$ADMIN_DIR/02-nginx-erp.sibbc.org.conf" "$NGINX_CONF"
	sudo nginx -t && sudo systemctl reload nginx
	die "TLS config test failed; reverted to HTTP-only vhost"
fi
sudo systemctl reload nginx
ok "HTTPS vhost live"

# ---------------------------------------------------------------- optional sudoers
step "Optional: allow theiox to restart only helpdesk-bench without a password"
read -r -p "    Install /etc/sudoers.d/theiox-helpdesk-restart? [y/N] " ans
if [[ ${ans,,} == y ]]; then
	sudo install -m 0440 "$ADMIN_DIR/03-sudoers-helpdesk-restart" /etc/sudoers.d/theiox-helpdesk-restart
	if sudo visudo -cf /etc/sudoers.d/theiox-helpdesk-restart; then
		ok "installed"
	else
		sudo rm -f /etc/sudoers.d/theiox-helpdesk-restart
		die "sudoers syntax check failed; file removed"
	fi
else
	ok "skipped"
fi

# ---------------------------------------------------------------- verify
step "Verify"
sleep 2
for h in "$SITE" onlinesupport.sibbc.org online.sibbc.org; do
	printf '    %-26s %s\n' "$h" "$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "https://$h/api/method/ping")"
done
echo
echo "Done. Sign in at https://$SITE/app as Administrator."
