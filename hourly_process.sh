#!/bin/bash
# Hourly WikiMasters cycle: open packs -> bulk-discard R/PC/C -> refill the
# 5 marketplace slots (degressive pricing, discard below the price floor).
# Drives the persistent Chrome through CDP; the human can watch everything
# live in noVNC. UI matchers are French (the game's interface is French).
cd /home/ubuntu/applications/wiki-masters
echo "=== $(date -u '+%F %T') opening packs ==="
python3 open_packs.py
echo "=== $(date -u '+%F %T') discarding R/PC/C cards ==="
python3 sweep_rpc.py
echo "=== $(date -u '+%F %T') updating the market ==="
python3 fill_ventes.py
echo "=== $(date -u '+%F %T') cycle finished ==="
