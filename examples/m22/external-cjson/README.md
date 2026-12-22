# M22.4 proyecto externo adaptado (cJSON 1.7.18)

Fuente upstream real fijada por `fetchurl` sha256
`03aa8068…f5ee5` (`DaveGamble/cJSON` v1.7.18) y adaptada sin cambiar el
codigo upstream: se compila `cJSON.c` como biblioteca Bionic con el toolchain
de `termuxpkgs` del flake publicado y se enlaza un test real que parsea JSON.
