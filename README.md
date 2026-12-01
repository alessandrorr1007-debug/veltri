# Veltri Tecnologic

Plataforma local para que empresas del sector informático atiendan consultas, coticen en soles,
validen compatibilidad y stock y registren borradores de demostración con revisión humana.

## Estado y alcance

Veltri Tecnologic, Andina Componentes y Pacífico PC usan la misma aplicación con catálogos,
precios, inventarios, políticas, cuentas y operaciones separados. La demo abre sin sesión
con el catálogo sintético de Veltri. El acceso administrativo permite seleccionar las empresas
autorizadas mediante una sesión local.

`POST /consulta` mantiene el contrato `ConsultaResponse`. `GET /catalogo` devuelve el
catálogo del ámbito autorizado. Las demostraciones de LCEL, HITL nativo y Deep Agents se
ejecutan por separado con MockLLM. La [arquitectura](docs/arquitectura.md) documenta la
plataforma, las demos y las evidencias históricas.

## Arquitectura y agentes A1 a A8
Arquitectura por capas implementada en `src/`: orquestador LangGraph (`src/graph/`),
capa de decisión y compuerta HITL (`src/core/`), ocho agentes tipados (`src/agents/`),
almacén de conocimiento RAG (`src/knowledge/`), herramientas deterministas (`src/tools/`),
fachada API FastAPI (`src/api/main.py`) e interfaz web local (`frontend/`).

- **D1 Ventas:** A1 Interpretación de intención, A2 Armado de configuración, A3 Cotización formal.
- **D2 Técnico:** A4 Validación de compatibilidad técnica según las reglas del catálogo sintético.
- **D3 Inventario:** A5 Verificación de stock disponible por SKU en almacén.
- **D4 Pedidos y Pagos:** A6 Comparación de importes, A7 Registro de borradores idempotentes, A8 Seguimiento de pedidos.

```mermaid
flowchart TD
    UI[Frontend Web Local] -->|POST /consulta| API[API FastAPI: main.py]
    API --> SES[Sesión local y empresa autorizada]
    SES --> DB[(SQLite comercial por empresa)]
    SES --> SEG[Seguridad de entrada y privacidad]
    SEG -->|valido| ORQ[Orquestador LangGraph]
    SEG -->|inyeccion| DLQ[Cola Local DLQ]
    ORQ --> A1[A1 Intención]
    A1 --> DOM{Agentes D1 a D4}
    DOM -->|Ventas| A2[A2 Armado] & A3[A3 Cotización]
    DOM -->|Técnico| A4[A4 Compatibilidad]
    DOM -->|Inventario| A5[A5 Stock]
    DOM -->|Pagos/Pedidos| A6[A6 Pagos] & A7[A7 Pedidos] & A8[A8 Seguimiento]
    DOM -->|Conocimiento| RAG[Chroma y citas por empresa]
    DOM --> HER[Herramientas Deterministas]
    DOM --> DEC[Capa Decisión y HITL]
    DEC -->|ConsultaResponse tipado| API
    API --> UI
```

## HITL y casos CP-1 a CP-7
Stock agotado, pago discordante, incompatibilidad de socket y exceso de presupuesto exigen
revisión humana obligatoria (HITL). Las probabilidades o confianza alta del LLM nunca conceden
autorización. Los siete casos dorados (`evals/casos_dorados.json`) están integrados y verificados
mediante pruebas de flujo y API con los fixtures históricos. Los precios y existencias de otras
empresas pueden producir resultados distintos.
- **CP-1:** Cotización gaming sintética dentro del presupuesto.
- **CP-2:** Inyección de prompt bloqueada y registrada en DLQ.
- **CP-3:** Ryzen 5 5500 sin stock; revisión y alternativas.
- **CP-4:** Presupuesto insuficiente para la configuración solicitada.
- **CP-5:** Pago discrepante; revisión humana, sin conciliación bancaria real.
- **CP-6:** Borradores idempotentes mediante SHA-256.
- **CP-7:** Armador determinista por rangos de presupuesto.


## Instalación y operación local

### Portales del cliente y del personal

| Servicio | Dirección | Acceso |
|---|---|---|
| Portal del cliente | [localhost:3000](http://localhost:3000/) | Acceso directo con identidad sintética y sesión propia |
| Panel del personal | [localhost:3001](http://localhost:3001/) | Acceso directo con identidad sintética de administrador de empresa |
| API FastAPI | [localhost:8765](http://localhost:8765/) | Contratos existentes y consola de demostración integrada |

El lanzador `--portales` habilita acceso directo sin formularios ni credenciales en ambos portales. El backend crea sesiones con cookies independientes, solo desde orígenes locales permitidos y conexiones loopback. Las identidades reservadas acceden a las tres empresas sintéticas sembradas, sin privilegios generales. La consola integrada conserva su autenticación habitual. Si falla la conexión, los portales muestran un aviso y permiten reintentar.

Los portales sirven archivos locales y llaman a una única API. Comparten SQLite, Chroma,
el catálogo por empresa, LangGraph y A1–A8. Las cookies de cliente y personal son distintas.
El backend admite CORS con credenciales solo desde los dos orígenes de la tabla.

En Windows, instala el entorno y crea el administrador general una sola vez si todavía
no existe. Arranca y detén los tres servicios con el mismo perfil de datos:

```powershell
py -3.14 scripts/veltri_local.py instalar
.\.venv\Scripts\python.exe scripts/veltri_local.py administrador --usuario admin_local
.\.venv\Scripts\python.exe scripts/veltri_local.py iniciar --portales
.\.venv\Scripts\python.exe scripts/veltri_local.py detener
```

En Linux usa `python3.14` y `.venv/bin/python`. Abre cada portal con el hostname
`localhost` para que el navegador conserve sus cookies y el origen permitido.
Los clientes se registran en la empresa sintética Veltri. Las otras empresas y los
roles del personal se gestionan desde el panel con cuentas autorizadas.

Después de aceptar la cotización, el cliente puede reportar el importe y presentar una
referencia de comprobante sintética como `DEMO-RECIBO`. Ventas verifica la referencia y el
importe, solicita regularización o rechaza. El portal actualiza las notificaciones periódicamente
mientras la pestaña está visible. El dashboard del personal permite revisar el estado de los
expedientes y el historial incluye las revisiones HITL. No se cargan comprobantes reales.

Perfil nativo con **CPython 3.14 x64**, navegador y Git para trabajar con el repositorio.
Los comandos usan el intérprete del entorno virtual sin activación.

**Windows (PowerShell)**

```powershell
py -3.14 scripts/veltri_local.py instalar
.\.venv\Scripts\python.exe scripts/veltri_local.py comprobar
.\.venv\Scripts\python.exe scripts/veltri_local.py administrador --usuario admin_local
.\.venv\Scripts\python.exe scripts/veltri_local.py iniciar
```

**Linux**

```sh
python3.14 scripts/veltri_local.py instalar
.venv/bin/python scripts/veltri_local.py comprobar
.venv/bin/python scripts/veltri_local.py administrador --usuario admin_local
.venv/bin/python scripts/veltri_local.py iniciar
```

Abre [Veltri en el navegador local](http://127.0.0.1:8765/). El comando de inicio reserva
loopback y arranca un solo proceso con MockLLM, sin credenciales de proveedores ni configuración `.env`.
Para detenerlo usa **Ctrl+C** en su terminal. Desde otro terminal, usa el mismo intérprete y
ejecuta `scripts/veltri_local.py estado` o `scripts/veltri_local.py detener`.

La página abre directamente la consola de demostración con MockLLM y su catálogo sintético,
también cuando el servidor se inicia con el perfil Groq. Para acceder
a las empresas privadas y al proceso de pedidos, abre **Administrar empresas** e inicia sesión.
El comando de administrador se ejecuta una vez, con el servidor detenido y una contraseña
local de al menos 12 caracteres. Ingresa con esa cuenta y selecciona Veltri Tecnologic,
Andina Componentes o Pacífico PC. En **Historial y administración** puedes configurar empresas,
gestionar catálogos y asignar perfiles. La marca, el chat y las operaciones corresponden a la
empresa activa. Se mantienen MockLLM y los pagos y pedidos simulados.

El catálogo comercial, los perfiles, las cotizaciones, los borradores y las revisiones
persisten en SQLite. Chroma se sincroniza desde el catálogo y las políticas de cada empresa.
Para un respaldo local, detén el servidor y copia `chroma_db/plataforma/`.

En **Historial y administración → Solicitudes, cotizaciones y pedidos** se abre el proceso
TO-BE. El cliente registra una solicitud por rango o selección, recibe una propuesta y puede
aceptarla, declinarla o ajustar los requisitos. Las decisiones y versiones se conservan en SQLite.
Una cuenta gestora puede revisar abastecimiento tras actualizar el catálogo. Cuando el cliente
acepta y reporta el importe de pago, otra cuenta gestora verifica la referencia sintética y decide
si autoriza, solicita regularización o rechaza. El plazo de pago es de 24 horas y el resultado
queda disponible en el panel local. La demo no envía mensajes externos, cobra ni despacha.

Los comandos del proceso están en `POST /plataforma/procesos` y
`POST /plataforma/procesos/{id}/eventos`. Devuelven el expediente en `ConsultaResponse.proceso`.
`GET /plataforma/procesos` lista los expedientes visibles según la sesión y empresa activa.
La [matriz BPMN–implementación](docs/arquitectura.md#matriz-bpmnimplementación) enlaza las rutas
con sus pruebas locales.
El modo explícito `iniciar --demo-legada` se conserva para las verificaciones históricas
con datos separados.

Para desarrollar y ejecutar las pruebas, añade `--desarrollo` al comando de instalación.
Luego ejecuta `scripts/verificar.py` e instala el hook con `scripts/instalar_hooks.py`.
Consulta los límites operativos y la propuesta académica en la [arquitectura](docs/arquitectura.md).

## IA real opcional con Groq

El perfil predeterminado conserva MockLLM y no realiza conexiones externas. Para habilitar
inferencia real, guarda una clave nueva en `GROQ_API_KEY` dentro del archivo local `.env`
(ignorado por Git) y ejecuta:

```powershell
py -3.14 scripts/veltri_local.py iniciar --ia-groq
```

El modelo predeterminado es `openai/gpt-oss-20b`, servido por Groq. Puedes definir
`LLM_MODEL` en `.env` para seleccionar otro modelo compatible. El lanzador limita
la salida de red al servicio de inferencia de Groq por HTTPS; el modo normal, las pruebas,
la indexación y las demostraciones permanecen sin red y usan MockLLM. Las instrucciones y
los datos de la consulta se envían a Groq para inferencia; no incluyas datos personales o
credenciales. La clave permanece en `.env`, nunca en código, documentación ni GitHub.
El uso de la API puede generar cargos según el modelo y la tarifa de la cuenta.

## Estructura y navegación del repositorio

El **frontend** está en `frontend/` y el **backend Python** en `src/`. Se mantienen
estas rutas para preservar los imports, el instalador y las pruebas existentes.

### Aplicación

| Ubicación | Responsabilidad |
|---|---|
| [frontend/](frontend/) | Interfaz web: HTML, CSS y JavaScript |
| [frontend/index.html](frontend/index.html) | Entrada de la interfaz |
| [frontend/js/api.js](frontend/js/api.js) | Comunicación con la API |
| [frontend/js/app.js](frontend/js/app.js) | Comportamiento de la interfaz |
| [frontend/css/](frontend/css/) | Estilos y tokens visuales |
| [src/](src/) | Backend completo |
| [src/api/main.py](src/api/main.py) | Entrada de FastAPI y rutas comerciales |
| [src/api/empresas.py](src/api/empresas.py) | Sesiones, autorización y gestión de empresas |
| [src/plataforma.py](src/plataforma.py) | Persistencia comercial SQLite y aislamiento por tenant |
| [src/graph/](src/graph/) | Orquestación LangGraph, estado y nodos |
| [src/core/](src/core/) | Modelos, seguridad, autonomía, decisiones y HITL |
| [src/schemas/](src/schemas/) | Contratos Pydantic de entrada y salida |
| [src/tools/](src/tools/) | Cálculos y herramientas deterministas |
| [src/knowledge/](src/knowledge/) | Recuperación RAG, ingesta e índice Chroma |
| [src/config.py](src/config.py) | Configuración del backend |

### Agentes y demostraciones

| Ubicación | Responsabilidad |
|---|---|
| [src/agents/d1_ventas/](src/agents/d1_ventas/) | A1 interpretación, A2 armado y A3 cotización |
| [src/agents/d2_tecnico/](src/agents/d2_tecnico/) | A4 compatibilidad |
| [src/agents/d3_inventario/](src/agents/d3_inventario/) | A5 inventario |
| [src/agents/d4_pedidos/](src/agents/d4_pedidos/) | A6 pagos, A7 pedidos y A8 seguimiento |
| [src/academic/](src/academic/) | Demostraciones independientes de Deep Agents, LCEL y HITL |
| [src/academic/deep_agents_semana11.py](src/academic/deep_agents_semana11.py) | Coordinador académico, especialistas y memoria virtual |

### Datos, pruebas y operación

| Ubicación | Responsabilidad |
|---|---|
| [data/](data/) | Catálogo, compatibilidad y políticas sintéticas |
| [evals/](evals/) | Casos dorados, evaluación académica, supuestos económicos y línea base protegida |
| [src/economia.py](src/economia.py) | TCO, ROI, payback, VAN y escalabilidad económica |
| [tests/](tests/) | Pruebas unitarias y de integración |
| [scripts/veltri_local.py](scripts/veltri_local.py) | Instalación, inicio y operación local |
| [scripts/verificar.py](scripts/verificar.py) | Verificación integral |
| [scripts/](scripts/) | Demos, mediciones, exportación y controles de desarrollo |
| [.github/workflows/](.github/workflows/) | Integración continua en main |
| [requirements.txt](requirements.txt) | Dependencias de ejecución |
| [requirements-dev.txt](requirements-dev.txt) | Dependencias de desarrollo |
| [pyproject.toml](pyproject.toml) | Configuración del proyecto Python |
| [.env.example](.env.example) | Ejemplo de configuración sin secretos |

Los datos persistentes generados durante la ejecución se mantienen localmente en
`chroma_db/plataforma/`. No deben confundirse con los datos sintéticos versionados
ni publicarse con información privada o credenciales.

### Documentación técnica y SDD

| Ubicación | Responsabilidad |
|---|---|
| [AGENTS.md](AGENTS.md) | Constitución técnica, invariantes y reglas de desarrollo |
| [docs/arquitectura.md](docs/arquitectura.md) | Arquitectura, especificaciones, trazabilidad SDD, despliegue y evaluación económica |
| [docs/agentes/deep-agents-semana11.md](docs/agentes/deep-agents-semana11.md) | Documentación del Deep Agent |
| [docs/evidencias/](docs/evidencias/) | Registro operativo histórico protegido; no es una carpeta de entregables académicos generales |

Los diagramas BPMN del informe se gestionan fuera del repositorio.

## Uso de IA
Codex asistió en la preparación, datos sintéticos, documentación y pruebas.
El equipo debe revisar la entrega y responde por su uso; no se declara revisión
humana ya realizada ni uso de otros asistentes no comprobado.

## Aviso
Precios, stock, fichas y políticas de ejemplo NO son datos reales de la tienda.
Las decisiones propuestas en data/politicas.md requieren aprobación. No usar
este catálogo para vender o prometer compatibilidad de modelos comerciales.
