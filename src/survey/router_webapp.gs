/**
 * Web App de Google Apps Script que distribuye participantes en modo round-robin
 * exacto entre los 8 Google Forms creados por createAllSurveyForms().
 */

function doGet(e) {
  const props = PropertiesService.getScriptProperties();
  const urlsJson = props.getProperty('FORM_URLS_JSON');
  if (!urlsJson) {
    return HtmlService.createHtmlOutput('<p>Error: primero ejecuta createAllSurveyForms().</p>');
  }

  const urls = JSON.parse(urlsJson);
  const lock = LockService.getScriptLock();
  lock.waitLock(10000);

  let idx = 0;
  try {
    idx = parseInt(props.getProperty('ROUND_ROBIN_INDEX') || '0', 10);
    props.setProperty('ROUND_ROBIN_INDEX', String(idx + 1));
  } finally {
    lock.releaseLock();
  }

  const assignedBlock = (idx % urls.length) + 1;
  const targetUrl = urls[idx % urls.length];

  const html = `
    <!DOCTYPE html>
    <html lang="es">
    <head>
      <meta charset="UTF-8">
      <meta name="viewport" content="width=device-width, initial-scale=1.0">
      <title>Asignando encuesta...</title>
      <style>
        body { font-family: system-ui, -apple-system, sans-serif; display: flex; justify-content: center;
               align-items: center; min-height: 100vh; margin: 0; background: #f8fafc; color: #1e293b; }
        .card { background: #fff; padding: 2rem; border-radius: 12px; box-shadow: 0 4px 16px rgba(0,0,0,0.08);
                max-width: 420px; text-align: center; }
        .btn { display: inline-block; margin-top: 1.2rem; padding: 0.8rem 1.4rem; background: #2563eb;
               color: #fff; text-decoration: none; border-radius: 8px; font-weight: 600; }
      </style>
    </head>
    <body>
      <div class="card">
        <h2>Cargando tu encuesta...</h2>
        <p>Se te ha asignado el <strong>Bloque ${assignedBlock}</strong>. Si no redirige automáticamente en 2 segundos, haz clic abajo:</p>
        <a class="btn" href="${targetUrl}" target="_top" rel="noopener">Abrir encuesta ahora</a>
      </div>
      <script>
        setTimeout(function() {
          window.top.location.replace("${targetUrl}");
        }, 400);
      </script>
    </body>
    </html>
  `;

  return HtmlService.createHtmlOutput(html)
    .setTitle('Encuesta de Calidad en Noticias Digitales')
    .setXFrameOptionsMode(HtmlService.XFrameOptionsMode.ALLOWALL);
}

/** Utilidad opcional para verificar cuántos clics acumula el enrutador */
function checkRouterStatus() {
  const props = PropertiesService.getScriptProperties();
  Logger.log('Total asignaciones entregadas: %s', props.getProperty('ROUND_ROBIN_INDEX') || '0');
}