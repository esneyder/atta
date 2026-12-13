# Cuenta propia de la fábrica (`atta account`)

La fábrica deja de usar por fuerza la sesión activa de Claude Code: `atta account link claude` la enlaza a otra cuenta, y el registro de proveedores deja lugar para enlazar otros.
Rama: `feat/cuenta-fabrica` (desde `origin/develop` en cfe878b), worktree `../atta-cuenta`.

## Specs

- **S1** Usuario, textual: «actualmente atta toma la sesion activa de claude code, pero a veces no quiero que tome esa sesion, si no que pueda asignar otra cuenta solo para la fabrica».
- **S2** Usuario, textual: «implementemos la opcion 1» (opción 1 = cuenta separada para la fábrica con `CLAUDE_CONFIG_DIR`, `CLAUDE_CODE_OAUTH_TOKEN` o `ANTHROPIC_API_KEY`, sin Pi).
- **S3** Usuario, textual: «revisemos si es mejor por medio de un comando de atta que haga todo el flujo de enlazar la fabrica con una cuenta de claude».
- **S4** Usuario, textual: «tambien pensarlo para que se pueda enlazar otros proveedores».
- **S5** Reglas vigentes: multiplataforma (D2); la configuración la cambian solo personas, nunca un agente; sin enlace, la fábrica se comporta exactamente como antes (hereda la sesión activa).

## Tasks

| ID | Specs | Route | Estado | Commit |
|---|---|---|---|---|
| T1 | S2, S4, S5 | `accounts.py`: registro de proveedores (solo `claude`), `$ATTA_HOME/accounts.json` 0600, entorno de la fábrica (limpia las variables de credenciales heredadas y aplica las del enlace); `runner.run_agent` lo aplica y, si el archivo es inválido, falla cerrado | hecho (L5, L7) | 12c1d58 (código), docs en el commit siguiente |
| T2 | S1, S3, S4 | Comando `atta account` (status / link / unlink) con los métodos login (`claude auth login` con su propio `CLAUDE_CONFIG_DIR`), token y api-key; verificación con `claude auth status --json`; fake claude con `auth`; el guard niega link/unlink a los agentes | hecho (L5, L7) | 12c1d58 (código), docs en el commit siguiente |
| T3 | S1, S5 | `atta doctor` muestra qué cuenta usa la fábrica (sin enlace, ninguna línea); GUIA §7.4, §10 y §14, README | hecho (L5, L7) | 12c1d58 (código), docs en el commit siguiente |

## Log

- **L1** (usuario) «analicemos lo siguiente. actualmente atta toma la sesion activa de claude code, pero a veces no quiero que tome esa sesion, si no que pueda asignar otra cuenta solo para la fabrica. eso es posible? si implementamos los de pi, pi si tiene ya configurado el manejo de multiples cuentas de claude, ahi la fabrica tomaria esas sesiones de claude dede pi ?»
- **L2** (usuario) «implementemos la opcion 1, revisemos si es mejor por medio de un comando de atta que haga todo el flujo de enlazar la fabrica con una cuenta de claude, tambien pensarlo para que se pueda enlazar otros proveedores. arranca en un worktree nuevo tomado de develop»
- **L3** Evidencia: `runner.run_agent` (`runner.py:259`) es el único lanzamiento headless de `claude` y hereda `os.environ`. `claude 2.1.337` trae `claude auth login|logout|status`. Con `CLAUDE_CONFIG_DIR=<vacío>`, `claude auth status --json` devuelve `loggedIn: false` y sale 1: la credencial queda aislada por carpeta, también en el Keychain de macOS.
- **L4** Decisiones (sin humano disponible en la sesión): sí, un comando (`atta account`), porque el flujo tiene pasos que se olvidan (carpeta propia, login con esa carpeta, comprobar que no es tu misma cuenta) y doctor necesita un registro que leer. El enlace es de la máquina (`$ATTA_HOME/accounts.json`, como `watch.json`), no del repo: `atta/config.json` lo leen los agentes y viaja por git. Un enlace por proveedor. Sin enlace no cambia nada. Con enlace, la fábrica quita del entorno heredado `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN` y `CLAUDE_CONFIG_DIR` antes de poner los del enlace, para que una variable de tu shell no gane sin que lo notes. Un `accounts.json` ilegible hace fallar el job en vez de caer en tu sesión personal. Entrega: `feature-branch-chain`.
- **L5** T1-T3 inline. RED: `tests/test_accounts.py` sin el módulo. GREEN: 29 tests; prueba real contra claude 2.1.337 con `ATTA_HOME` temporal (`status` sin enlace, `link --method api-key --secret-stdin`: archivo 0600, carpeta 0700). La primera versión de doctor agregaba una línea ✓ sin enlace y rompía 16 tests de su salida exacta: ahora calla sin enlace (S5). Falla previa y ajena: `test_cli.GateInProcessTest.test_pass_exit_0` falla en cualquier worktree enlazado, también sobre `origin/develop` limpio.
- **L6** Verificación independiente (gentle-ai-verify, Risk: item 2 credenciales, item 3 entorno compartido del runner): S1, S2 cumplidos; S3 con B2; S4 parcial (A1); S5 incumplido por B1. B1: el guard no negaba `atta account link|unlink` a los agentes. B2: `atta account --json status` ignoraba `--json`. Advisories: A1 extensibilidad sobrestimada; A2 el tmp con el secreto quedaba si fallaba el replace; A3 un tmp viejo conservaba su modo; A4 `--config-dir` existente se cambiaba a 0700; A5 token/api-key no se validan contra el servidor; A6 `--relogin` ignoraba un logout fallido; A7 `config_dir` relativo aceptado; A8 mensaje de OSError. A9 (Windows `claude.cmd`) es igual que el `runner.command()` existente: fuera de alcance.
- **L7** Arreglos: B1 `account: {link, unlink}` en `guard._ATTA_MUTATING` (agentes: deny; sesión de la persona: ask); B2 `--json` del subcomando con `default=SUPPRESS`; A1 los comandos de login/logout/status y la lectura del estado pasan a `Provider` y el docstring dice el límite real; A2/A3 `_save` borra el tmp viejo, abre con `O_EXCL` y borra el tmp si falla; A4 solo se cambia el modo de una carpeta que Atta crea; A5 documentado y avisado en la salida de `link`; A6 logout fallido o sesión que sigue: rechazo; A7 `config_dir` debe ser absoluto; A8 «No pude leer o escribir». Las sondas del verificador quedaron como `HardeningTest` (38 tests).
- **L8** Commits: `12c1d58` feat(account) (código, guard, doctor y tests: una unidad, ~990 líneas, la mayoría el módulo nuevo y sus tests) y el commit de docs que cierra la feature. Suite completa: 3291 tests, única falla la ajena de L5. Entrega: `feature-branch-chain` desde `develop`; push y PR quedan para el usuario.
