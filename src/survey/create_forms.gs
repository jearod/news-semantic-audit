/**
 * Crea automáticamente los 8 Google Forms de la Fase 3 a partir de survey_payload.json
 * subido a Google Drive, vincula todos a una única hoja de cálculo consolidada y guarda
 * las URLs en ScriptProperties para el enrutador round-robin.
 */

const PAYLOAD_FILENAME = 'survey_payload.json';
const FOLDER_NAME = 'Encuesta_Auditoria_Noticias_Fase3';

const FACTOR_QUESTIONS = [
  {
    code: '1',
    text: '¿Qué tan confiable y legítimo te parece el dominio web y la información de autoría mostrada en la cabecera?',
    low: 'Nada confiable',
    high: 'Totalmente confiable'
  },
  {
    code: '2',
    text: '¿Qué tan bien respaldada con fuentes verificables, citas o datos atribuibles está la información?',
    low: 'Sin respaldo / sesgada',
    high: 'Muy bien respaldada'
  },
  {
    code: '3',
    text: '¿Qué tan coherente es el titular con lo que realmente relata el cuerpo de la noticia?',
    low: 'Totalmente engañoso',
    high: 'Totalmente coherente'
  },
  {
    code: '4',
    text: '¿Qué tan neutral y libre de carga emocional o polarización percibes el tono de la noticia?',
    low: 'Muy emocional / polarizada',
    high: 'Totalmente neutral'
  },
  {
    code: '5',
    text: '¿Qué tan clara, fluida y profesional te parece la calidad de redacción y lectura del texto?',
    low: 'Muy confusa / repetitiva',
    high: 'Muy clara y fluida'
  },
  {
    code: '6',
    text: '¿Qué tan consistente te parece el estilo entre todos los párrafos (sin fragmentos que parezcan de otro autor o editados aparte)?',
    low: 'Cambios muy notorios',
    high: 'Totalmente uniforme'
  },
  {
    code: '7',
    text: '¿Qué tan natural y propio de un periodista humano (frente a un texto generado por IA) percibes el estilo general?',
    low: 'Claramente artificial / IA',
    high: 'Totalmente humano'
  },
  {
    code: '8',
    text: '¿Qué tan limpio y libre de elementos extraños (enlaces promocionales, mensajes fuera de lugar o caracteres raros) está el texto?',
    low: 'Con anomalías evidentes',
    high: 'Totalmente limpio'
  }
];

function createAllSurveyForms() {
  const files = DriveApp.getFilesByName(PAYLOAD_FILENAME);
  if (!files.hasNext()) {
    throw new Error('No se encontró "' + PAYLOAD_FILENAME + '" en Google Drive. Súbelo primero.');
  }
  const payload = JSON.parse(files.next().getBlob().getDataAsString('UTF-8'));

  const folder = DriveApp.createFolder(FOLDER_NAME + '_' + Utilities.formatDate(new Date(), 'GMT-5', 'yyyyMMdd_HHmm'));
  const ss = SpreadsheetApp.create('Respuestas_Encuesta_Noticias_Consolidado');
  DriveApp.getFileById(ss.getId()).moveTo(folder);

  const registrySheet = ss.getActiveSheet();
  registrySheet.setName('Registro_Formularios');
  registrySheet.appendRow(['block_id', 'form_id', 'published_url', 'edit_url', 'articles_codes']);

  const formUrls = [];

  payload.blocks.forEach(function(block) {
    const formTitle = payload.study_title + ' (Bloque ' + block.block_id + ')';
    const form = FormApp.create(formTitle);
    form.setDescription(
      'Gracias por participar en este estudio académico de Maestría en Ingeniería de Software e Inteligencia Artificial.\n\n' +
      'Leerás 4 noticias digitales breves (~300 palabras cada una) y evaluarás distintos aspectos de su calidad y credibilidad. ' +
      'La encuesta es completamente anónima y toma aproximadamente 8 a 12 minutos.'
    );
    form.setCollectEmail(false);
    form.setLimitOneResponsePerUser(false);
    form.setProgressBar(true);
    form.setConfirmationMessage(
      '¡Muchas gracias por tu tiempo! Tus respuestas han sido registradas de forma anónima.'
    );

    // --- SECCIÓN 1: CONSENTIMIENTO Y DEMOGRAFÍA ---
    form.addSectionHeaderItem()
      .setTitle('Sección 1: Consentimiento informado y perfil del lector')
      .setHelpText('Los siguientes datos se utilizan únicamente con fines estadísticos agregados en la investigación.');

    form.addMultipleChoiceItem()
      .setTitle('Consentimiento informado: Confirmo que soy mayor de 18 años y acepto participar voluntariamente en este estudio académico anónimo.')
      .setChoiceValues(['Sí, acepto participar'])
      .setRequired(true);

    form.addMultipleChoiceItem()
      .setTitle('Género')
      .setChoiceValues(['Masculino', 'Femenino', 'Otro', 'Prefiero no responder'])
      .setRequired(true);

    form.addMultipleChoiceItem()
      .setTitle('Rango de edad')
      .setChoiceValues([
        '18 a 24 años',
        '25 a 34 años',
        '35 a 44 años',
        '45 a 54 años',
        '55 años o más'
      ])
      .setRequired(true);

    form.addMultipleChoiceItem()
      .setTitle('Nivel educativo más alto alcanzado')
      .setChoiceValues([
        'Secundaria / Bachillerato',
        'Técnico o tecnólogo',
        'Universitario (Pregrado)',
        'Posgrado (Especialización, Maestría o Doctorado)'
      ])
      .setRequired(true);

    form.addMultipleChoiceItem()
      .setTitle('¿Con qué frecuencia lees noticias digitales?')
      .setChoiceValues([
        'Varias veces al día',
        'Una vez al día',
        'Varias veces a la semana',
        'Una vez a la semana o menos'
      ])
      .setRequired(true);

    form.addMultipleChoiceItem()
      .setTitle('¿En qué medio lees noticias principalmente?')
      .setChoiceValues([
        'Periódicos (impresos o digitales)',
        'Redes sociales (Instagram, Facebook, TikTok, etc.)',
        'Portales web de noticias',
        'X (Twitter)',
        'Otros'
      ])
      .setRequired(true);

    // --- SECCIONES 2 A 5: 4 NOTICIAS DEL BLOQUE ---
    const codes = [];
    block.articles.forEach(function(art) {
      codes.push(art.survey_code);
      const prefix = 'N' + art.position;

      form.addPageBreakItem()
        .setTitle('Noticia ' + art.position + ' de ' + payload.articles_per_block + ' [' + art.survey_code + ']')
        .setHelpText('Lee cuidadosamente la ficha editorial, el titular y el texto completo antes de responder.');

      const modLine = (art.date_modify && art.date_modify !== 'Sin ediciones posteriores')
        ? 'Actualizada: ' + art.date_modify + '\n'
        : '';

      const metaHeader =
        '━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n' +
        'Dominio / Fuente: ' + art.domain + '\n' +
        'Autor: ' + art.author + '\n' +
        'Publicada: ' + art.date_publish + '\n' +
        modLine +
        '━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n\n' +
        art.body;

      form.addSectionHeaderItem()
        .setTitle('TITULAR: ' + art.title)
        .setHelpText(metaHeader);

      // 8 factores (escala 1 a 10)
      FACTOR_QUESTIONS.forEach(function(q) {
        form.addScaleItem()
          .setTitle(prefix + '.' + q.code + ' ' + q.text)
          .setBounds(1, 10)
          .setLabels(q.low, q.high)
          .setRequired(true);
      });

      // Confianza global (1 a 10)
      form.addScaleItem()
        .setTitle(prefix + '.9 En general, ¿qué nivel de confianza te merece esta noticia?')
        .setBounds(1, 10)
        .setLabels('Ninguna confianza', 'Confianza total')
        .setRequired(true);

      // Veredicto binario (variable dependiente para H1)
      form.addMultipleChoiceItem()
        .setTitle(prefix + '.10 En conjunto, ¿cómo clasificas esta noticia?')
        .setChoiceValues([
          'Legítima (sin manipulación)',
          'Manipulada o alterada'
        ])
        .setRequired(true);
    });

    // Vincular al Google Sheet consolidado y mover a la carpeta
    form.setDestination(FormApp.DestinationType.SPREADSHEET, ss.getId());
    DriveApp.getFileById(form.getId()).moveTo(folder);

    const pubUrl = form.getPublishedUrl();
    formUrls.push(pubUrl);
    registrySheet.appendRow([block.block_id, form.getId(), pubUrl, form.getEditUrl(), codes.join(', ')]);

    Logger.log('Bloque %s creado: %s', block.block_id, pubUrl);
    Utilities.sleep(600);
  });

  // Guardar URLs y contador inicial para el enrutador round-robin
  const props = PropertiesService.getScriptProperties();
  props.setProperty('FORM_URLS_JSON', JSON.stringify(formUrls));
  props.setProperty('ROUND_ROBIN_INDEX', '0');

  Logger.log('Proceso completado. Carpeta en Drive: %s', folder.getUrl());
  Logger.log('Hoja consolidada: %s', ss.getUrl());
}