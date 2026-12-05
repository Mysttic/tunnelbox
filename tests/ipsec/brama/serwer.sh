#!/bin/sh
# Serwer TCP za bramą testu (Mysttic/tunnelbox#23). Na każde połączenie odpowiada linią
# „tunnelbox-ipsec <adres nadawcy>”, a potem odsyła wszystko, co dostanie. Adres nadawcy
# z puli bramy (10.231.3.0/24) pokazuje, że ruch przyszedł tunelem, bo tylko tunel ma
# adres z tej puli.
set -eu

# odpowiedzi dla adresów z puli wracają przez bramę: tylko ona zna drogę do tunelu
ip route replace 10.231.3.0/24 via 10.231.2.2

# $SOCAT_PEERADDR ustawia socat dopiero w procesie obsługującym połączenie, więc ten skrypt
# ma go przekazać dalej bez rozwijania (SC2016 ostrzega właśnie przed brakiem rozwinięcia).
# shellcheck disable=SC2016
exec socat -d TCP-LISTEN:7000,fork,reuseaddr \
  SYSTEM:'echo tunnelbox-ipsec $SOCAT_PEERADDR; exec cat'
