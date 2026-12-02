# Changelog

Lo que trae cada versión. El número sigue [SemVer](https://semver.org/lang/es/):

- **1.x.0**: algo nuevo.
- **1.0.x**: arreglos.
- **2.0.0**: algo que cambia cómo se usa o se instala (hay que leer la nota antes de actualizar).

Qué versión tienes: `terminal version`, `make doctor` o la primera línea de `./install.sh`. Verás
uno de estos formatos:

- `v1.0.0`: exactamente esa versión.
- `v1.0.0-3-gabc1234`: 3 commits después de ella.
- `-dirty` al final: hay cambios sin commit.

Para publicar una versión, mira [Publicar una versión](#publicar-una-versión) al final.

## [Sin publicar]

### Cambios
- **El proyecto se llama ahora `terminal-helm`** (antes `terminal-setup`). Al volver a ejecutar `./install.sh`, una instalación anterior se pasa sola al nombre nuevo:
  - Las marcas de `~/.zshrc`, `~/.tmux.conf` y `~/.zshenv` cambian de nombre. Las líneas que hay entre ellas siguen igual.
  - Las copias de seguridad pasan a `~/.terminal-helm-backup/`.
  - El enlace para carpetas con espacios es ahora `~/.local/share/terminal-helm`. El antiguo se queda hasta que cierres las terminales abiertas, y `./uninstall.sh` lo quita.
- El comando `terminal` y la variable `TERMINAL_SETUP` no cambian.
- **Los plugins solo cambian con `install/plugins.lock`.** `update` y `Ctrl+a U` ya no hacen `git pull` de cada plugin, que ejecutaba en cada shell y en tmux lo que hubiera ese día en su repo: los dejan en el commit del lock. Para subir de versión: `make bump-plugins` (muestra qué cambia con enlaces para revisarlo), probar y commitear el lock. `make doctor` avisa de un plugin que no está en su commit.
- **`./install.sh` ya no actualiza el sistema sin preguntarte.** Antes, volver a ejecutarlo hacía `update` (`apt full-upgrade` y `autoremove --purge`) dentro del «¿Seguimos?». Ahora es una pregunta aparte; con `--yes` no se actualiza salvo que añadas `--update`. `make update` (o `./install.sh --update`) actualiza sin preguntar; `make install-no-update` ni pregunta.
- **Volver a ejecutar `./install.sh` deja todo en las versiones de `install/versions.sh` y `install/plugins.lock`**: las herramientas descargadas (fzf, starship, lazygit, yq, fastfetch, tmux compilado) se descargan de nuevo si tu copia es de otra versión, y un plugin fuera de su commit vuelve a él. Un plugin cuyo commit no se puede fijar ya no se queda a medias en la última versión de su repo.
- **`make bump-versions`**: sube `install/versions.sh` a la última versión de cada herramienta en GitHub, con su sha256 publicado (lo comprueba con el fichero de checksums cuando lo hay). Revisa el diff, `make test-install` y commitea. `make doctor` avisa de una herramienta descargada que no está en la versión de `versions.sh`.
- **`clean` dice lo que va a borrar y pregunta antes**; `clean -y` no pregunta.
- **`killport` para el programa con SIGTERM** (cierra sus conexiones y borra sus ficheros de pid y bloqueo) y solo usa SIGKILL si a los 3 s sigue vivo; antes era `kill -9` directo. Solo acepta un número de puerto (1-65535): `killport abc` ya no responde «not in use».
- **Disk › Folders: «Move to the trash…»** junto a «Delete… no undo»: a la papelera del sistema (`gio trash`, o la del escritorio; en macOS, `~/.Trash`), solo dentro del mismo disco. Las carpetas del sistema y las delicadas (`/usr`, `/etc`, `/var`, Homebrew, `~/.ssh`, `~/.gnupg`, `~/.config`…) ya no se pueden borrar ni mover desde aquí.
- **ssh: «Forget the old key (ssh-keygen -R …)…»** en el menú de un host cuya clave cambió o es desconocida (pregunta antes), y luego te propone conectar para aceptar la nueva. Los hosts que solo están en tu historial se prueban solo si los usaste en los últimos 30 días, y 20 como mucho.
- **git: «Fetch every repo» agrupa los fallos por servidor** («no answer from git.corp: 12 repos · VPN?») y deja de intentarlo con el resto de repos de un servidor que no contesta. Un fetch se rinde a los 10 s sin conexión (si no tienes tu propio comando ssh configurado).
- **docker: la pestaña Merged enseña el error real de `docker compose config`** en vez de «a missing .env?».
- Se quitan `tmux/system/docker-fit.sh` (el nombre antiguo de `top-fit.sh`) y la opción `--links-only` (ahora `--config-only`). Si tu monitor se creó antes de la 1.0.0, `make monitor` lo rehace.

### Arreglos
- **El bloqueo del monitor ya no está en `/tmp`** con un nombre que se podía adivinar, y abrirlo ya no vacía nada: va en la carpeta privada del socket de tmux. En macOS, otro usuario del equipo podía dejar un enlace con ese nombre y hacer que se vaciara un fichero tuyo.
- **El instalador borra siempre sus temporales**, también cuando algo falla a mitad (descarga con sha256 incorrecto, error de apt o de compilación). Además, ya no usa `~/.zshrc.tmp` (ni `.tmux.conf.tmp`, `.zshenv.tmp`), que podían ser ficheros tuyos.
- La barra de estado en macOS pregunta una sola vez los núcleos y la RAM, y suma la CPU y la memoria en bash sin lanzar `awk`: unos 10 ms menos en cada actualización (cada 5 segundos y por terminal).
- La guía ya no intenta borrar `/dev/null` cuando no puede crear su fichero temporal.
- El instalador lee `/etc/os-release` sin dejar `NAME`, `VERSION`, `ID`… definidas en todo el script.
- `make bench` avisa de que necesita Linux en vez de fallar con «MONITOR DID NOT START» en macOS.
- **Las sesiones guardadas vuelven siempre al abrir la primera terminal.** tmux-continuum se saltaba a veces la restauración: si veía otro proceso `tmux` al arrancar (las llamadas del autoguardado o de la propia espera), creía que había otro servidor. Ahora, si no se ha restaurado nada y no hay ninguna en marcha, la restauración se lanza igualmente.
- **Al convertir una instalación con enlaces, tu `~/.zshrc.local` sigue cargándose después del repo**, como antes. Hasta ahora, la línea de terminal-helm quedaba al final y tus alias, `compdef` y funciones se cargaban antes que los del repo. Con `--dry-run`, el aviso de prompts o gestores de plugins que chocan revisa también ese fichero.
- **Los plugins de tmux no se cargaban.** tpm busca las líneas `set -g @plugin` leyendo los ficheros de configuración, pero solo sigue un `source-file` con `~` o `$HOME`, y `~/.tmux.conf` carga el repo con `$TERMINAL_SETUP`: no encontraba ninguno. Funcionaba lo que el repo llama directamente (autoguardado, restaurar al abrir, logging, extrakto), pero no `Ctrl+a u` (fzf-url), `Ctrl+a Ctrl+r`, la recarga al guardar la configuración (autoreload) ni la restauración propia de continuum. Ahora la lista va en `@tpm_plugins`, que tpm lee tal cual.
- **Se podía perder el último guardado de sesiones.** tmux-resurrect nombra cada guardado por el segundo y borra uno nuevo igual al anterior: dos guardados en el mismo segundo (cerrar todas las pestañas de Windows Terminal a la vez, que desconecta todos los clientes) escribían el mismo fichero y el segundo lo borraba, así que al abrir no se restauraba nada. Ahora todos los guardados pasan por `tmux/system/save.sh`: uno cada vez y nunca dos en el mismo segundo. En macOS, si `flock` de Homebrew no está en el PATH del hook, el bloqueo lo hace el `perl` del sistema; sin ninguno de los dos, un fichero con el pid que solo se da por abandonado si su proceso murió y tiene más de un minuto (antes, dos guardados podían borrarse el bloqueo el uno al otro).
- **docker: la pestaña Compose enseñaba contraseñas** escritas como `${VAR:-valor}` (`POSTGRES_PASSWORD: ${PG_PASS:-hunter2}`). Ahora se ve `${PG_PASS:-••••}`. También se ocultaba de más el argumento que sigue a `--no-password`, y `["--password=x"]` perdía su `"]`.
- **`Ctrl+a x`, `Ctrl+a *` y el menú del panel tomaban un script en marcha por una shell parada** (`./deploy.sh` también se llama `bash`): `Ctrl+a x` cerraba el panel sin preguntar. Ahora miran si la shell está esperando en su prompt.
- **«Copy word / line / link» del menú del panel cambiaba el texto**: expandía `~` y `$VARIABLES` y podía perder un `;` o las comillas.
- **Procesos y puertos (macOS): parar un proceso comprueba que sigue siendo el mismo** con la hora de arranque leída junto a la fila, no al abrir la pregunta (un pid reutilizado entretanto ya no recibe la señal). Puertos ya no congela el panel en macOS mientras `lsof` contesta, ni ninguno de los dos si tmux no responde.
- **Un error en una acción ya no cierra el panel** (guardar una nota con el disco lleno, un fichero de solo lectura…): sale en rojo abajo. Lo mismo en los logs de Docker y en el selector de sesiones.
- **Un byte que no es UTF-8 en `~/.apt-notes.tsv` ya no rompe las pestañas de paquetes**, y guardar una nota que falla deja el fichero como estaba.
- **docker, ssh y git ya no pueden pedir una contraseña en mitad de un panel** (un contexto de Docker `ssh://`, una clave con passphrase): fallan y lo dicen. Los fetch de git ya no ejecutan el fsmonitor de un repo.
- **Menos trabajo de fondo:** la barra de estado ya no ejecuta el script de continuum cada 5 s; arrastrar el borde de la terminal reajusta el monitor una vez y no cientos; la pestaña Status de un repo lanza unos 5 procesos git en vez de 19 por cada 3 refrescos.
- **zsh: las cachés de inicio y de autocompletado se rehacen al actualizar la herramienta** (apt y brew conservan la fecha del paquete, y se quedaba el init viejo), y se escriben de forma atómica (resurrect abre muchas shells a la vez).
- **`terminal kill-all` dentro de una sesión con una comilla en el nombre (`it's`)** dejaba esa sesión abierta y no guardaba, aunque decía que las había cerrado todas.
- **zsh arranca unos 4 ms antes (21 → 17 ms):** el `PROMPT2` de starship va ya calculado en la caché (antes se ejecutaba `starship` en cada shell; la caché se rehace también al cambiar el tema), y comprobar el ssh-agent compartido es conectar a su socket, sin lanzar `ssh-add -l`.
- **Contraseñas que aún se veían en Docker › Compose / Dockerfile:** las de un mapa en una línea (`environment: {POSTGRES_PASSWORD: x}`) y las escritas en la línea de debajo de su clave.
- **Sesiones: una descripción ya no puede ir a parar a otra sesión.** Si cerrabas la sesión desde otra terminal mientras escribías su descripción, tmux la buscaba por prefijo y la escribía en otra (`foo` → `foobar`). Un error al describir o abrir una sesión ya no cierra la lista: sale en rojo. Describir una sesión que ya se ha cerrado dice «not open any more» en vez de guardar una descripción que heredaría la próxima sesión con ese nombre.
- **Sesiones: renombrar o describir mientras se cierra otra ya no pierde descripciones.** Renombrar (con `terminal rename`, desde el selector o con `Ctrl+a $`) reescribía `~/.tmux/descriptions.tsv` sin el candado que usa el cierre de sesiones; si coincidían (un `kill-all`, por ejemplo), una de las dos escrituras se perdía o volvía una descripción ya borrada. Ahora todos usan el mismo candado. Un nombre con `\` también se lleva su descripción al renombrarlo.
- **Procesos, Puertos, Carpetas y Repo: un nombre con códigos de escape ya no puede colorear, ocultar texto ni añadir enlaces** en el panel (cualquier programa puede ponerse ese nombre, y un fichero también): salen como `?`.
- **Carpetas:** borrar dos veces seguidas una carpeta que aún se estaba borrando ya no lanza un segundo `rm -rf` ni resta su tamaño dos veces (dice «still deleting…»). Los ficheros sueltos en `/tmp` vuelven a poderse borrar cuando `/tmp` es su propio disco (tmpfs, como en WSL). Mover a la papelera un nombre que no es UTF-8 ya no falla, y los ficheros borrados mientras `du` medía ya no cuentan como «sin permiso».
- **Discos (WSL):** ya no aparece como disco lleno, en rojo, `/usr/src/linux-headers-…`, que WSL monta de solo lectura.
- **Discos: un disco de red caído (NFS, SMB) ya no deja el panel congelado.** El `df` que no contestaba se esperaba para siempre, y el panel no volvía a actualizarse. Ahora se abandona a los 10 s: los discos locales siguen actualizándose y el de red se queda con sus últimos tamaños, en gris («not answering»). El `df` completo se vuelve a probar cada 5 minutos.
- **Carpetas (WSL): no se ofrece borrar nada dentro de las carpetas de Windows.** Antes solo se protegían `C:\Windows`, `Program Files`… y su primer nivel, así que se ofrecía borrar `C:\Windows\System32\drivers` o el `AppData` de un usuario. Ahora está protegido todo lo que hay dentro de `Windows`, `Program Files`, `ProgramData` y la papelera de Windows, en mayúsculas o minúsculas, y también cada usuario y su `AppData`. Se pueden borrar los ficheros de `C:\Windows\Temp` y lo que hay dentro de `AppData\Local`, como las cachés.
- **Limpieza:** con `$XDG_DATA_HOME` definido, medía y vaciaba otra papelera que la de «Move to the trash». En macOS ya no se congela un segundo al aparecer (preguntaba `brew --cache`).
- **Docker:** un daemon que no contesta a tiempo (colgado, o un contexto `ssh://`) ya no vacía la lista diciendo que Docker no está: dice que no contesta y deja lo último que vio. Un contenedor pausado o sin arrancar ya no dice «exit code 0». En los logs, una línea que no se entiende ya no salta al principio del log completo.
- **Git › Repo:** el Diff muestra un fichero renombrado como renombrado (no como borrado + nuevo) y los nombres con acentos tal cual (no `caf\303\251`). Un `core.sshCommand` tuyo ya no puede abrir una ventana de contraseña (ssh anterior a 8.4 con `DISPLAY`).
- **SSH › Keys:** añadir o quitar una clave del agente ya no congela el panel con un agente lento (el puente de Windows en WSL, 1Password).
- **Las tablas:** al escribir en un prompt largo se ve siempre el final de lo que escribes; un filtro largo deja ver su final y su ✕; las líneas con emoji (❤️) ya no se salen del panel; la marca de «ocupado» de una fila ya no desaparece mientras sigue trabajando otra acción en ella; en paneles muy estrechos ya no se envía un código de escape inválido. Un `EDITOR` en blanco o un log con la hora en micro/nanosegundos ya no rompen el panel.
- **`Ctrl+a U`** ya no deja la terminal esperando mientras actualiza los plugins: lo hace en segundo plano y enseña el resultado al acabar.
- Un valor de una opción de tmux con un tabulador ya no descoloca las demás que lee el panel.
- **Más rápido:** Carpetas con 22 000 entradas, de 266 a 152 ms por refresco; el reparto de líneas del panel de logs, entre 2 y 3 veces más rápido (se nota al buscar); buscar el host real de cada repo en un `~/.ssh/config` grande (800 hosts, 51 ficheros), de 418 a 33 ms.
- Una línea en blanco o un comentario con sangría en `install/plugins.lock` ya no hace que el instalador intente clonar un plugin sin nombre (y avise de un fallo), ni que `make doctor` lo dé por perdido.
- `terminal open NOMBRE ../carpeta` y `terminal start NOMBRE ../carpeta` guardan la ruta completa, no la relativa.
- `tests/install/run.sh` borra su contenedor si lo interrumpes, y los tests esperan a que pase lo que comprueban en vez de pausas fijas.
- `make bench` ya no carga plugins ni guarda sesiones en tu carpeta de resurrect.
- Tests: la detección de WSL ya no falla en macOS (el test usaba el `uname` real en vez del falso).
- Tests: `tests/shell/terminal.sh` y `tests/shell/zsh.sh` (en `make test`), y 51 tests unitarios nuevos del pintado de las tablas, los paneles y sus parsers.
- Tests: `tests/shell/save.sh` (en `make test`) prueba los guardados simultáneos con los tres bloqueos (flock, perl, fichero con pid), y un test sin `/proc` prueba en Linux el camino de macOS para parar procesos. `make test-install` ya no espera que Ubuntu 26.04 compile tmux (trae la 3.6).

## [1.0.0] — 2026-11-04

La primera versión etiquetada: todo lo que había hasta ahora.

### Instalación
- `./install.sh` (o `make install`) en **Ubuntu 24.04 / 26.04**, **WSL** y **macOS**.
  - Instala lo que falta, en las versiones que hacen falta. Lo que no está en apt se descarga y se comprueba con sha256 antes de usarlo.
  - Una vez instalado, cada nueva ejecución también actualiza.
- **Tus ficheros siguen siendo tuyos.** `~/.zshrc`, `~/.tmux.conf` y `~/.zshenv` reciben un bloque entre marcas al final, con copia de seguridad. `./uninstall.sh` quita exactamente ese bloque.
- Funciona aunque el repo esté en una carpeta con espacios (a través de un enlace en `~/.local/share/terminal-setup`).
- Utilidades:
  - `make doctor`: comprueba que todo esté en su sitio.
  - `terminal files`: qué ha puesto la instalación y para qué sirve cada cosa.
  - `--dry-run`, `--config-only` y `--no-update`: variantes del instalador.

### zsh
- Prompt de starship, autocompletado con fzf-tab, autosuggestions y syntax highlighting.
- Funciones: `update`, `clean`, `extract`, `rgf`, `fe`, `serve`, `ports`, `killport`, `dps`, `dsh`, `fkill`…
- Arranca en unos 50 ms: las salidas de las herramientas quedan en caché y los autocompletados pesados se cargan solo cuando se usan.

### tmux
- **Ratón y teclado para todo.** Menús, una guía con búsqueda (`Ctrl+a ?`) y un menú rápido (`Ctrl+a Space`).
- **Sesiones:**
  - Selector de sesiones con vista previa y descripciones.
  - El comando `terminal` gestiona las sesiones.
  - Puedes elegir qué sesión abren las terminales nuevas.
- **Las sesiones se guardan cada 5 minutos** y se restauran al arrancar.
- Plugins fijados a versiones probadas (`install/plugins.lock`).

### Monitor del sistema (sesión `system`)
- **Siete pestañas:**
  - **info**: fastfetch, btop y recursos.
  - **monitor**: procesos y puertos.
  - **disk**: carpetas, discos y limpieza.
  - **packages**: apt, snap y brew, con buscador y actualizaciones.
  - **ssh**: hosts, claves y túneles.
  - **docker**: contenedores, detalles y logs en vivo con búsqueda.
  - **git**: tus repos, con estado, diff, log, ramas y stash.
- Paneles interactivos:
  - pasar el ratón resalta;
  - clic derecho abre el menú;
  - escribir filtra;
  - todo lo que borra o para algo pregunta antes.
- Ligero:
  - fuera de la vista no hace nada;
  - los paneles de detalle siguen al principal sin sondear;
  - Docker se lee con streaming (`docker stats`) y eventos (`docker events`).
- Se repara solo: si cierras un panel o una pestaña, vuelve.

### Para desarrollar el repo
- `make check` (sintaxis y shellcheck).
- `make test`: tests unitarios del monitor y de las funciones del instalador.
- `make smoke`: cada panel en un tmux privado.
- `make test-install`: la instalación en contenedores Ubuntu.
- `make bench`: la CPU del monitor.
- CI en GitHub Actions en cada push, con las acciones fijadas por commit. Dependabot propone las versiones nuevas.

[Sin publicar]: https://github.com/kibanly/terminal-helm/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/kibanly/terminal-helm/releases/tag/v1.0.0

---

## Publicar una versión

1. **Pasa lo apuntado a la nueva versión.** Mueve lo que haya bajo **[Sin publicar]** a una sección `## [X.Y.Z] — AAAA-MM-DD`. Si es la primera, basta con poner la fecha a la de 1.0.0.
2. **Crea la etiqueta:** `make release VERSION=X.Y.Z`. Comprueba que no hay cambios sin commit, que la sección existe y que los tests pasan; después crea la etiqueta `vX.Y.Z`.
3. **Súbela:** `git push origin main vX.Y.Z`. El workflow `release` crea la release en GitHub con el texto de esa sección.

En las demás máquinas, `git pull` y `./install.sh`. La primera línea del instalador dice qué versión quedó.
