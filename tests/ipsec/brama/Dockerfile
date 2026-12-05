# Brama IPsec i serwer TCP za nią do testu prawdziwego tunelu (Mysttic/tunnelbox#23,
# tests/ipsec/compose.yml). Jeden obraz, dwie role: brama.sh (domyślnie) albo serwer.sh.
# strongSwan z pakietów Debiana, tych samych co w obrazie Tunnelboxa (Dockerfile w katalogu
# głównym), tylko po drugiej stronie tunelu.
FROM debian:bookworm-slim

# policy-rc.d: jak w Dockerfile Tunnelboxa, postinst strongSwana bez tego próbuje startować usługę.
# Wtyczki standard i extra jak u Tunnelboxa: bez extra każde wywołanie swanctl pisze do logu
# bramy, że nie znalazło części wtyczek z listy, a ten log czyta się po błędzie testu.
RUN printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d && \
    chmod +x /usr/sbin/policy-rc.d && \
    apt-get update && \
    apt-get install -y --no-install-recommends \
        charon-systemd strongswan-swanctl \
        libstrongswan-standard-plugins libstrongswan-extra-plugins \
        iproute2 socat && \
    apt-get clean && rm -rf /var/lib/apt/lists/* && \
    rm -f /usr/sbin/policy-rc.d

COPY strongswan-brama.conf /etc/strongswan.d/brama.conf
COPY swanctl.conf /etc/swanctl/swanctl.conf
COPY brama.sh serwer.sh /usr/local/bin/
RUN chmod 600 /etc/swanctl/swanctl.conf && \
    chmod +x /usr/local/bin/brama.sh /usr/local/bin/serwer.sh

CMD ["brama.sh"]
