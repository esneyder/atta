# AGENTS.md: operar Atta por una persona

Guía para agentes LLM (Claude Code, Pi, Codex…) que ayudan a una persona a instalar, configurar y
usar Atta. No es para los agentes de la colonia (`atta-*`).

> Este archivo es del repositorio de Atta. La plantilla que `atta init` instala en los proyectos de
> los usuarios es otra (`atta/templates/AGENTS.md`); no la edites aquí: cambiarla hace que
> `atta doctor` avise en todos los proyectos.

## Qué es Atta

- Una fábrica de software: un issue de GitHub con la label `atta` pasa por agentes de Claude Code
  (evaluar → especificar → construir → probar → revisar) y termina en un PR contra `develop`.
- La **espina** (el CLI `atta`, Python sin dependencias) es la dueña de estados, Filtro, merge y
  guardas; los agentes solo escriben un artefacto cada uno.
- Atta integra siempre en `develop`; el release a `main` es de la persona.

## Secuencia de uso

Acompaña a la persona paso a paso; los comandos de configuración los corre ella.

| # | Paso | Comando |
|---|---|---|
| 1 | Instalar (una vez por máquina) | `pipx install "git+https://github.com/esneyder/atta@develop"` |
| 2 | Preparar el proyecto (raíz, en `develop`) | `atta init` |
| 3 | Llenar `atta/checks.json` y commitear `atta/`, `.claude/`, `.gitignore` | (editar y commitear) |
| 4 | Verificar | `atta doctor` |
| 5 | Opcional: cuenta propia de la fábrica | `atta account link claude [--method login\|token\|api-key]` |
| 5b | Opcional: cuenta de GitHub por proyecto | `atta account link github <usuario>` (o `atta init --github-account <usuario>`) |
| 6 | Activar la fábrica (una vez por máquina) | `atta watch install`; luego `atta watch status` |
| 7 | Más proyectos | `atta init` en cada uno (o `atta watch add`) |
| 8 | Crear issues con la label `atta` | skill `atta-ticket` o a mano |
| 9 | Seguir los jobs | `atta status`, `atta queue --plan`, `atta-board` |
| 10 | Responder a un job en `needs-human` | `atta feedback <job> <texto>` |
| 11 | Merge | automático en riesgo bajo; si no, lo mergea la persona |

La cuenta de la fábrica es **global de la máquina** (`$ATTA_HOME/accounts.json`): nada por
proyecto, sin `atta init`, se lee en cada lanzamiento de agente. Pide que el servicio corra el
Atta actualizado y el mismo `ATTA_HOME` que guardó `atta watch install` (por defecto
`~/.config/atta`). Una cuenta por máquina.

La cuenta de GitHub es **por proyecto** (`atta account link github <usuario>` en la raíz del
proyecto): sin enlace se usa la cuenta activa de `gh`; con enlace, cada `gh` y `git` de ese proyecto
usan esa cuenta, y varios proyectos de cuentas distintas corren a la vez sin cambiar la activa. El
usuario va en `$ATTA_HOME/accounts.json` y el token se pide a `gh` en cada uso (la cuenta debe tener
sesión: `gh auth login`). Límites: con `origin` por SSH git empuja con la llave SSH (`atta doctor`
avisa) y una cuenta bot aparte queda fuera de alcance.

## Qué puedes correr tú y qué no

**Libres (solo lectura):** `atta status`, `atta summary`, `atta queue` (`--plan`), `atta doctor`,
`atta account status`, `atta settings` y `atta settings get`, `atta models`, `atta profiles`
(y `show`), `atta watch status`, `atta watch list`. `atta init --check` y `atta work --status` solo
leen, pero el guard cubre `init` con cualquier opción y `work` en cualquier forma dentro de un
subagente: pídeselos a la persona.

**Solo la persona los corre o aprueba** (el guard los niega a los agentes; en la sesión de la
persona pide su aprobación):

| Grupo | Comandos |
|---|---|
| Configuración (`_ATTA_MUTATING` en `atta/spine/guard.py`) | `atta init` (cualquier opción), `atta settings set\|reset`, `atta models set\|unset\|reset\|fallback`, `atta profiles use\|clear`, `atta account link\|unlink` (también `github`) |
| Solo quien opera Atta (`_ATTA_DRIVER_ONLY`; se niegan a un subagente) | `atta work` (arrancar o controlar el conductor), `atta feedback` (responder a la colonia), `atta model-failed` |

Otros comandos que cambian estado o gastan (`atta watch install|uninstall|add|remove`,
`atta merge`, `atta reopen`, `atta start`): propónselos a la persona y corre solo lo que ella pida.
Si el guard niega o pregunta, dale el comando exacto para su terminal; no lo rodees.

## Nunca

- Leer ni imprimir `$ATTA_HOME/accounts.json`, tokens, API keys ni credenciales (ni pedirlos en el
  chat). El enlace pide el secreto sin mostrarlo.
- Cambiar la configuración por tu cuenta, ni editando `atta/config.json` o `atta/checks.json` a mano.
- Mergear a `main`, empujar fuera de `atta/*` o hacer `gh pr merge`.

## Dónde mirar

| Para… | Ve a |
|---|---|
| Instalar y la secuencia de uso | `README.md` (Primeros pasos) |
| Un comando, sus opciones y salidas | `docs/GUIA.md` §7 (`atta <cmd> --help` también) |
| Cuenta de la fábrica y de GitHub por proyecto | `docs/GUIA.md` §7.4 `account` |
| La máquina y el servicio | `docs/GUIA.md` §7.6 `atta watch` |
| Seguridad y guard | `docs/GUIA.md` §14 |
| Problemas | `docs/GUIA.md` §16 y `atta doctor` |

## Tests

```bash
python3 -m tests.run_parallel        # toda la suite en paralelo (-j N fija los procesos)
python3 -m tests.run_parallel --list # ids descubiertos, sin correrlos
```

Los tests de navegador piden Chrome y Node 22+. Ver `docs/GUIA.md` §15.
