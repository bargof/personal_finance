# Dejar la iMac 2013 como servidor

La iMac correrá Linux desde un SSD externo, con la web y la API en Docker y
Tailscale para entrar desde fuera. Su disco interno, con macOS, no se toca.

**Por qué Linux y no macOS:** Tailscale pide macOS 12 y una iMac 2013 llega
sólo a Catalina (10.15). Además, en Linux Docker no necesita máquina virtual,
que con 8 GB de RAM se nota.

Mientras no llegues al paso 6, la MacBook sigue siendo el servidor, como hoy.

| Dónde | Símbolo en los comandos |
|---|---|
| En la MacBook | 💻 |
| En la iMac | 🖥️ |

---

## 1. Antes de comprar nada

- [ ] **Confirma el modelo.** Pasa `scripts/diagnostico_servidor.sh` a la iMac
      con una USB y corre en su Terminal `bash diagnostico_servidor.sh`. No
      cambia nada, sólo lee. Apunta modelo, RAM y si dice `Solid State: No`.
- [ ] **Confirma que es el disco.** Abre Monitor de Actividad mientras va lenta.
      Si el CPU está casi libre y hay memoria, el lento es el disco: es lo más
      probable en una iMac con disco duro. Si el CPU está al 100 %, avísame
      antes de comprar: el SSD no lo arreglaría.
- [ ] **Revisa la salud del disco.** Utilidad de Discos → el disco → «Estado
      S.M.A.R.T.». Si no dice «Verificado», está fallando.
- [ ] **Respalda lo que te importe de la iMac**, en Time Machine o en otro
      disco. No sigas sin esto: un error al elegir disco en el paso 3 lo borra.

## 2. Qué comprar o juntar

- [ ] **SSD externo USB 3, de 500 GB** (250 GB alcanzan). Un SATA basta: el USB
      de la iMac es el límite, así que no pagues de más por uno muy rápido.
- [ ] **USB de 8 GB o más**, que se va a borrar, para el instalador.
- [ ] **Cable de red** de la iMac al módem. El wifi de estas iMac suele
      necesitar un controlador aparte en Linux; con cable te lo ahorras, y para
      un servidor es más estable.
- [ ] **Teclado con cable**, al menos para instalar: los inalámbricos a veces no
      responden al arrancar.

## 3. Instalar Ubuntu Server en el SSD

1. 💻 Descarga **Ubuntu Server 26.04 LTS** para Intel/AMD (amd64) de
   <https://ubuntu.com/download/server>. Que diga *Server*, no *Desktop*.
2. 💻 Grábalo en la USB con [balenaEtcher](https://etcher.balena.io). Si la Mac
   dice que no puede leer el disco, elige **Expulsar**, no «Inicializar».
3. 🖥️ Apaga la iMac. Conecta la USB, el SSD, el cable de red y el teclado.
4. 🖥️ Enciéndela con **Option (⌥)** apretada y elige **EFI Boot**.
5. 🖥️ En el instalador:

   | Pregunta | Qué poner |
   |---|---|
   | Red | La de cable; debe mostrar una dirección IP |
   | Disco | *Use an entire disk* y **el SSD externo** |
   | Cifrado (LUKS) | Actívalo y guarda bien la contraseña (ver abajo) |
   | Nombre del servidor | `servidor` |
   | Usuario | `finanzas` |
   | *Install OpenSSH server* | **Sí** |
   | Extras (snaps, Docker…) | Ninguno; Docker se instala después |

> ⚠️ **Antes de confirmar el disco, revisa marca y tamaño.** El interno suele
> ser de 1 TB. Si eliges ese, se borra macOS con todo lo que tenga.

> **Sobre el cifrado:** si se roban el SSD, nadie puede leer tus finanzas. A
> cambio, cada vez que la iMac se reinicie hay que escribir la contraseña en su
> teclado. Sin cifrado arranca sola, pero el disco queda legible.

6. 🖥️ Al terminar, quita la USB y reinicia con **Option (⌥)**. Elige el SSD con
   **Control** apretado: así queda como el arranque de siempre.
7. 🖥️ Entra con tu usuario y corre `ip -4 addr`. Apunta la IP, algo como
   `192.168.1.50`.

**Si el SSD no aparece al arrancar:** cámbialo de puerto USB y desconecta lo
demás. Si sigue igual, restablece la NVRAM: enciende con
**Option + Command + P + R** unos 20 segundos.

## 4. Preparar el servidor

Desde aquí ya no necesitas estar frente a la iMac:

```bash
# 💻 cambia la IP por la tuya
ssh finanzas@192.168.1.50
```

```bash
# 🖥️ actualizar, hora de México y lo que usa esta guía
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y ca-certificates curl rsync sqlite3
sudo timedatectl set-timezone America/Mexico_City
id -u      # debe decir 1000: es el usuario que usa el contenedor
```

**Docker** ([guía oficial](https://docs.docker.com/engine/install/ubuntu/)):

```bash
# 🖥️
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}")
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker $USER
exit       # sal y vuelve a entrar por ssh para que tome el permiso
```

Al volver a entrar, `docker run --rm hello-world` debe saludar.

**Tailscale** ([guía oficial](https://tailscale.com/docs/install/linux)):

```bash
# 🖥️ enseña un enlace: ábrelo y entra con tu cuenta de siempre
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up --hostname=servidor
```

En la [lista de máquinas](https://login.tailscale.com/admin/machines), abre el
menú de `servidor` y elige **Disable key expiry**. Si no, en unos meses se
desconecta solo.

**Que se apague la pantalla** sin dormir la iMac:

```bash
# 🖥️ se aplica al reiniciar
sudo sed -i 's/^GRUB_CMDLINE_LINUX_DEFAULT="/&consoleblank=60 /' /etc/default/grub
sudo update-grub
```

## 5. Copiar el código y probar, sin mover tus datos

```bash
# 💻 desde la carpeta del proyecto; usa la IP o el nombre «servidor»
rsync -av --exclude .venv --exclude .git --exclude ios --exclude data \
  --exclude logs --exclude .env --exclude __pycache__ \
  ./ finanzas@servidor:finanzas/
scp .env finanzas@servidor:finanzas/.env
```

`.env` lleva el token: al copiarlo, el iPhone sigue usando el mismo.

```bash
# 🖥️ crea las carpetas antes que Docker, para que sean tuyas y no de root
cd ~/finanzas && mkdir -p data logs && chmod 600 .env
docker compose up -d --build
docker compose ps      # las dos deben decir «healthy»
```

La primera vez tarda varios minutos. Arranca con una base vacía, sólo para
probar que todo levanta.

## 6. El cambio de verdad

A partir de aquí **manda la iMac**. Sólo puede haber un servidor: si registras
algo en los dos, quedan dos bases distintas y no se pueden juntar.

```bash
# 🖥️ 1. detén la prueba y borra su base vacía
cd ~/finanzas && docker compose down && rm -f data/finanzas.db*
```

```bash
# 💻 2. detén la MacBook, saca una copia sana y mándala
./scripts/servir.sh parar
sqlite3 data/finanzas.db ".backup data/finanzas.respaldo-mudanza.db"
sqlite3 data/finanzas.respaldo-mudanza.db "pragma integrity_check"   # debe decir ok
scp data/finanzas.respaldo-mudanza.db finanzas@servidor:finanzas/data/finanzas.db
```

```bash
# 🖥️ 3. arranca y publica, sólo dentro de tu Tailscale
cd ~/finanzas && docker compose up -d
curl http://127.0.0.1:8000/salud                       # {"ok":true}
sudo tailscale serve --bg --https=443  http://127.0.0.1:8501
sudo tailscale serve --bg --https=8443 http://127.0.0.1:8000
sudo tailscale serve status                            # apunta la dirección
```

- [ ] **En el iPhone:** Más → Conexión y seguridad. Cambia la dirección por la
      nueva, terminada en `:8443`. El token se queda igual (déjalo vacío).
- [ ] **Compara** disponible y patrimonio neto con los de antes.
- [ ] **Prueba con datos del celular**, sin wifi y con Tailscale activo.
- [ ] **Reinicia la iMac** (`sudo reboot`) y revisa que la app vuelva sola. Con
      cifrado, primero escribe la contraseña del disco en su teclado.
- [ ] **Ya no corras `servir.sh` en la MacBook.** Tendría datos viejos.

**Si algo sale mal:** en la iMac, `docker compose down`; en la MacBook,
`./scripts/servir.sh privado`, y regresa la dirección anterior en el iPhone. Tu
base de la MacBook sigue intacta. Lo que hayas registrado ya en la iMac no
estará ahí.

## 7. Respaldos (no te lo saltes)

Un respaldo diario en la iMac, que guarda los últimos 30:

```bash
# 🖥️
mkdir -p ~/respaldos
cat > ~/respaldar.sh <<'EOF'
#!/bin/bash
set -euo pipefail
cd "$HOME/respaldos"
destino="finanzas-$(date +%Y%m%d-%H%M%S).db"
sqlite3 "$HOME/finanzas/data/finanzas.db" ".timeout 10000" ".backup $destino"
[ "$(sqlite3 "$destino" 'pragma integrity_check')" = ok ]
ls -1t finanzas-*.db | tail -n +31 | xargs -r rm --
EOF
chmod +x ~/respaldar.sh && ~/respaldar.sh && ls ~/respaldos
(crontab -l 2>/dev/null; echo "0 3 * * * $HOME/respaldar.sh") | crontab -
```

Eso no sirve si falla el SSD. Una vez por semana, trae una copia a la MacBook:

```bash
# 💻
mkdir -p ~/Documents/respaldos-finanzas
rsync -av finanzas@servidor:respaldos/ ~/Documents/respaldos-finanzas/
```

## 8. Para el día a día

| Quiero… | 🖥️ En `~/finanzas` |
|---|---|
| Ver si corre | `docker compose ps` |
| Ver errores | `docker compose logs --tail 50` |
| Reiniciar | `docker compose restart` |
| Detener | `docker compose down` (la base se queda) |
| Actualizar Ubuntu, cada mes | `sudo apt update && sudo apt full-upgrade -y` |

**Cuando cambie el código:** repite el `rsync` del paso 5 (nunca copies `data`)
y corre en la iMac `docker compose up -d --build`.

**Si se va la luz:** préndela con su botón. Docker y Tailscale arrancan solos.

**Seguridad:** no abras puertos en el módem y no uses `tailscale funnel`, que lo
haría público. Si pierdes el iPhone, quítalo de la lista de Tailscale y cambia
el token en la iMac: `python3 scripts/token_api.py --nuevo --mostrar` y luego
`docker compose up -d --force-recreate`.

---

*Escrita el 24 de diciembre de 2026. La imagen de Docker se probó en la MacBook;
en la iMac, nada de esto se ha probado todavía.*
