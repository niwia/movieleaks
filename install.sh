#!/bin/bash
# MovieLeaks v4 — GCP VM Deployment Script
# Run this on your local machine to copy and configure everything on the VM.

set -e

VM_USER="lbttabt"
VM_IP="34.30.78.40"
SSH_KEY="$HOME/.ssh/gcp_vm"

echo "=== 1. Creating remote directories ==="
ssh -i "$SSH_KEY" -o StrictHostKeyChecking=no "$VM_USER@$VM_IP" "mkdir -p /home/lbttabt/movieleaks/data"

echo "=== 2. Copying files to GCP VM ==="
scp -i "$SSH_KEY" database.py scrape.py server.py movieleaks.service "$VM_USER@$VM_IP:/home/lbttabt/movieleaks/"
scp -i "$SSH_KEY" kirby-fanart-11047.webp "$VM_USER@$VM_IP:/home/lbttabt/movieleaks/background.webp"

echo "=== 3. Setting permissions and systemd service ==="
ssh -i "$SSH_KEY" "$VM_USER@$VM_IP" "
    sudo mv /home/lbttabt/movieleaks/movieleaks.service /etc/systemd/system/
    sudo systemctl daemon-reload
    sudo systemctl enable movieleaks
    sudo systemctl restart movieleaks
"

echo "=== 4. Running initial scrape to populate database ==="
ssh -i "$SSH_KEY" "$VM_USER@$VM_IP" "python3 /home/lbttabt/movieleaks/scrape.py"

echo "=== 5. Setting up cron job (every 20 minutes) ==="
ssh -i "$SSH_KEY" "$VM_USER@$VM_IP" "
    (crontab -l 2>/dev/null | grep -F 'movieleaks/scrape.py') || (crontab -l 2>/dev/null; echo '*/20 * * * * python3 /home/lbttabt/movieleaks/scrape.py >> /home/lbttabt/movieleaks/data/cron.log 2>&1') | crontab -
"

echo "=== 6. Updating Caddyfile for path routing ==="
ssh -i "$SSH_KEY" "$VM_USER@$VM_IP" "
    if ! sudo grep -q 'steamddon.dedyn.io' /etc/caddy/Caddyfile; then
        echo -e '\nsteamddon.dedyn.io {\n    handle_path /movieleaks* {\n        reverse_proxy localhost:7000\n    }\n}' | sudo tee -a /etc/caddy/Caddyfile
        sudo systemctl reload caddy
        echo 'Caddy configuration updated and reloaded.'
    else
        # If the domain is already there but we want to make sure the subpath exists, check it
        if ! sudo grep -q 'handle_path /movieleaks\*' /etc/caddy/Caddyfile; then
            echo 'Warning: steamddon.dedyn.io exists but handle_path /movieleaks* is missing. Please edit Caddyfile manually.'
        else
            echo 'Caddyfile already configured.'
        fi
    fi
"

echo "=== Deployment successful! ==="
echo "Manifest URL: https://steamddon.dedyn.io/movieleaks/manifest.json"
