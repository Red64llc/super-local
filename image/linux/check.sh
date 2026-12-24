# Runs on the machine. Fails unless the hardening is really in effect.
set -eu
fail() { echo "not hardened: $*" >&2; exit 1; }
settings=$(sshd -T)
for setting in "port 2222" "passwordauthentication no" "kbdinteractiveauthentication no" "permitemptypasswords no" \
	"permitrootlogin without-password" "authenticationmethods publickey" "allowtcpforwarding local" \
	"allowagentforwarding no" "x11forwarding no"; do
	echo "$settings" | grep -qix "$setting" || fail "SSH setting '$setting' is missing"
done
ufw status verbose | grep -q "^Status: active" || fail "the firewall is off"
ufw status verbose | grep -q "deny (incoming)" || fail "the firewall lets traffic in"
open=$(ss -Hltn | awk '{print $4}' | grep -vE '^(127\.|\[::1\])' | sed 's/.*://' | sort -u | tr '\n' ' ')
[ "$open" = "2222 " ] || fail "open ports: $open"
passwords=$(awk -F: '$2 !~ /^[!*]/ {print $1}' /etc/shadow)
[ -z "$passwords" ] || fail "accounts with a password: $passwords"
systemctl is-active --quiet auditd || fail "no audit log"
echo "Hardening checked"
