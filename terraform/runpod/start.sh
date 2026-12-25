# Runs inside the container: key-only SSH and nothing else. The model server is started later, over SSH.
set -eu
# End the container when the time is over, even if nobody is connected any more. Runpod then deletes the pod.
(sleep "$TIME_LIMIT_S"; kill 1) &
if [ -d /opt/ssh ]; then # packages from our own image, see image/Dockerfile
	dpkg --install --refuse-downgrade /opt/ssh/*.deb
elif ! command -v sshd >/dev/null; then
	apt-get update -q
	apt-get install -yq --no-install-recommends openssh-server
fi
ssh-keygen -A # keys of its own for this machine, if the image came without
mkdir -p /run/sshd /root/.ssh
chmod 700 /root/.ssh
printf '%s\n' "$SSH_PUBLIC_KEY" > /root/.ssh/authorized_keys
chmod 600 /root/.ssh/authorized_keys
printf '%s\n' "$SSHD_CONFIG" > /etc/ssh/sshd_config.d/00-harden.conf
/usr/sbin/sshd -t
unset SSH_PUBLIC_KEY SSHD_CONFIG
(umask 077; export -p > /root/image.env) # an SSH session does not get the image's settings by itself
exec /usr/sbin/sshd -D
