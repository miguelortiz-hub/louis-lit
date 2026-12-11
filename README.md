# Louis Lit

Organiza promociones completas, anexos y una sola copia del acuerdo por expediente y cuaderno.

**[Abrir demo pública](https://louis-lit-demo-legal.miguel-ortiz357961.chatgpt.site/)**

La demo usa datos ficticios y permite buscar expedientes, filtrar fechas, consultar principal/incidental, descargar PDF y configurar hasta tres destinatarios generales o por expediente.

## Código y ejecución

Descarga y extrae **[Louis-Lit-codigo-publico.zip](./Louis-Lit-codigo-publico.zip)** para obtener el proyecto completo con sus PDF ficticios, logo y dependencias del visor. Los archivos principales también están disponibles para revisión en las carpetas `dist/` y `backend/`. No contiene credenciales ni documentos de clientes.

Con Python 3, desde la carpeta del proyecto:

```sh
python -m http.server 8000 --directory dist
```

Abre http://localhost:8000.

## Arquitectura

HTML, CSS y JavaScript; Python, Playwright, SQLite y pypdf para el servicio privado; bot independiente de Telegram en Node.js. Revisiones programadas a las 09:20 y 19:00 de Ciudad de México para persona física y jurídica privada.

## IA y alcance

Codex asistió el desarrollo, la integración y las pruebas. La síntesis de la demo es ilustrativa. La generación automática de síntesis con IA y las consultas históricas guiadas del bot están pendientes; Telegram en la demo es un simulador explícito. La agrupación de acuerdos utiliza reglas verificables.

La aplicación no acepta notificaciones personales ni abre acuerdos bloqueados. Los documentos reales y las credenciales permanecen en el servidor privado.

## Presentación

Proyecto para Legal AI Hackathon. Incluye un guion de video de menos de tres minutos.
