/**
 * Aplicación de Interfaz Web — Veltri Tecnologic
 * Controla la consola comercial, supervisión HITL y telemetría.
 * Sin librerías externas ni dependencias CDN.
 */

document.addEventListener('DOMContentLoaded', () => {
  const esCliente = Api.portal === 'cliente';
  const esPersonal = Api.portal === 'personal';
  document.body.dataset.portal = Api.portal;
  const portal = Boolean(Api.portal);
  const estadosPedido = ['pago_pendiente', 'revision_pago', 'confirmado', 'rechazado'];
  const modulos = esCliente ? [
    ['console', 'Asistente inteligente', 'terminal'], ['catalogo', 'Catálogo de hardware', 'cpu'],
    ['cotizaciones', 'Mis cotizaciones', 'code'], ['pedidos', 'Mis pedidos', 'shieldCheck'],
    ['avisos', 'Notificaciones', 'activity'],
  ] : [
    ['dashboard', 'Dashboard', 'activity'], ['solicitudes', 'Solicitudes', 'terminal'],
    ['cotizaciones', 'Cotizaciones', 'code'], ['inventario', 'Inventario', 'cpu'],
    ['abastecimiento', 'Abastecimiento', 'alertTriangle'],
    ['pedidos', 'Pagos y pedidos', 'shieldCheck'],
    ['revision', 'Revisión humana', 'checkCircle'], ['configuracion', 'Configuración', 'users'],
  ];
  const etiquetasProceso = {
    alternativas: 'Revisar componentes alternativos',
    abastecimiento: 'Pendiente de abastecimiento',
    sin_cotizacion: 'No hay cotización disponible',
    cotizacion_enviada: 'Cotización disponible',
    declinada: 'Cotización declinada',
    pago_pendiente: 'Pago pendiente',
    revision_pago: 'Pago en revisión por Ventas',
    confirmado: 'Pedido confirmado en la demostración',
    rechazado: 'Pedido rechazado',
  };
  // Estado local de la interfaz cliente
  const state = {
    theme: localStorage.getItem('veltri_theme') || 'light',
    activeTab: esPersonal ? 'dashboard' : 'console',
    tenant: null,
    peticiones: new AbortController(),
    lastResponse: null,
    contextoComercial: null,
    conversacion: null,
    revisionChat: 0,
    catalogo: null,
    catFiltro: 'todas',
    catalogoQuery: '',
  };

  // Elementos DOM (inicializados antes de usarse)
  const elements = {
    themeToggle: document.getElementById('theme-toggle'),
    tabBtns: document.querySelectorAll('.tab-btn'),
    views: document.querySelectorAll('.view-section'),
    chatMessages: document.getElementById('chat-messages'),
    chatForm: document.getElementById('chat-form'),
    chatInput: document.getElementById('chat-input'),
    btnSend: document.getElementById('btn-send'),
    typingIndicator: document.getElementById('typing-indicator'),
    proformaView: document.getElementById('proforma-view'),
    btnViewJson: document.getElementById('btn-view-json'),
    jsonModal: document.getElementById('json-modal'),
    jsonContent: document.getElementById('json-content'),
    btnCloseModal: document.getElementById('btn-close-modal'),
    btnCopyJson: document.getElementById('btn-copy-json'),
    catalogoGrid: document.getElementById('catalogo-grid'),
    catalogoSearch: document.getElementById('catalogo-search'),
    catFilterBtns: document.querySelectorAll('.cat-filter-btn'),
  };

  // Inicialización de tema
  document.documentElement.setAttribute('data-theme', state.theme);
  actualizarIconoTema();

  // Setup de eventos
  setupThemeToggle();
  setupNavigation();
  const proformaOriginal = elements.proformaView.innerHTML;
  setupChat();
  setupCatalogo();
  setupModals();
  setupEmpresas();


  // =========================================================================
  // Control de Tema Claro / Oscuro
  // =========================================================================
  function setupThemeToggle() {
    elements.themeToggle.addEventListener('click', () => {
      state.theme = state.theme === 'light' ? 'dark' : 'light';
      document.documentElement.setAttribute('data-theme', state.theme);
      localStorage.setItem('veltri_theme', state.theme);
      actualizarIconoTema();
    });
  }

  function actualizarIconoTema() {
    elements.themeToggle.innerHTML = state.theme === 'light'
      ? Icons.moon(18)
      : Icons.sun(18);
    elements.themeToggle.setAttribute(
      'aria-label',
      state.theme === 'light' ? 'Cambiar a modo oscuro' : 'Cambiar a modo claro'
    );
  }

  // =========================================================================
  // Navegación por pestañas
  // =========================================================================
  function setupNavigation() {
    if (portal) {
      const menu = document.querySelector('#portal-menu');
      const toggle = document.querySelector('#portal-toggle');
      menu.hidden = false;
      toggle.hidden = false;
      toggle.addEventListener('click', () => {
        const plegado = document.body.classList.toggle('menu-plegado');
        toggle.setAttribute('aria-expanded', String(!plegado));
        toggle.setAttribute('aria-label', plegado ? 'Expandir menú' : 'Plegar menú');
      });
      for (const [id, etiqueta, icono] of modulos) {
        const boton = document.createElement('button');
        boton.type = 'button';
        boton.dataset.modulo = id;
        boton.title = etiqueta;
        boton.innerHTML = Icons[icono](19);
        const nombre = document.createElement('span');
        nombre.textContent = etiqueta;
        boton.append(nombre);
        boton.addEventListener('click', () => {
          state.activeTab = id;
          actualizarVistaPortal();
          if (id === 'catalogo') cargarYRenderizarCatalogo();
          if (id === 'avisos') {
            document.querySelector('#notificaciones-cliente').dispatchEvent(new Event('veltri:avisos'));
          }
          if (!['console', 'catalogo', 'avisos'].includes(id) && state.tenant) {
            document.querySelector('#panel-empresas').dispatchEvent(new Event('veltri:modulo'));
          }
        });
        menu.append(boton);
      }
      actualizarVistaPortal();
      if (esCliente) {
        const rapidas = document.querySelector('#consultas-rapidas');
        for (const [nombre, mensaje] of [
          ['PC por S/ 3.500', 'Quiero armar una PC gamer por S/ 3500'],
          ['Consultar stock', '¿Tiene stock el CPU-AMD-5500?'],
          ['Consultar garantía', '¿Qué garantía ofrecen?'],
        ]) {
          const boton = document.createElement('button');
          boton.type = 'button';
          boton.className = 'btn-secondary';
          boton.textContent = nombre;
          boton.addEventListener('click', () => {
            if (elements.btnSend.disabled) return;
            elements.chatInput.value = mensaje;
            elements.chatForm.requestSubmit();
          });
          rapidas.append(boton);
        }
      }
      return;
    }
    elements.tabBtns.forEach((btn) => {
      btn.addEventListener('click', () => {
        const tab = btn.dataset.tab;
        state.activeTab = tab;

        elements.tabBtns.forEach((b) => b.setAttribute('aria-selected', 'false'));
        btn.setAttribute('aria-selected', 'true');

        elements.views.forEach((v) => {
          v.classList.remove('active');
          if (v.id === `view-${tab}`) {
            v.classList.add('active');
          }
        });

        if (tab === 'catalogo') {
          cargarYRenderizarCatalogo();
        }
      });
    });
  }



  function actualizarVistaPortal() {
    const tab = state.activeTab;
    const etiqueta = modulos.find(([id]) => id === tab)[1];
    document.querySelector('#portal-titulo').textContent = etiqueta;
    document.querySelectorAll('#portal-menu button').forEach(boton => {
      boton.setAttribute('aria-current', boton.dataset.modulo === tab ? 'page' : 'false');
    });
    elements.views.forEach(vista => {
      vista.classList.toggle('active', Boolean(state.tenant && vista.id === `view-${tab}`));
      vista.removeAttribute('role');
      vista.removeAttribute('aria-labelledby');
    });
    const panel = document.querySelector('#panel-empresas');
    panel.hidden = !state.tenant || ['console', 'catalogo', 'avisos'].includes(tab);
    panel.open = !panel.hidden;
    document.querySelector('#notificaciones-cliente').hidden = !state.tenant || tab !== 'avisos';
    if (tab === 'avisos') document.querySelector('#notificaciones-cliente').open = true;
  }

  // =========================================================================
  // Chat Interactivo
  // =========================================================================
  const rutaConversaciones = '/plataforma/conversaciones';

  async function apiConversacion(sufijo = '', method = 'GET') {
    const respuesta = await fetch(Api.url(rutaConversaciones + sufijo), {
      method, credentials: 'include', signal: state.peticiones.signal,
      headers: {'X-Veltri-Tenant': state.tenant},
    });
    if (!respuesta.ok) throw new Error(respuesta.status === 409
      ? 'El chat cambió en otra pestaña. Vuelve a cargar el portal.'
      : 'No se pudo acceder a la conversación.');
    return respuesta.status === 204 ? null : respuesta.json();
  }

  async function iniciarChat() {
    const revision = ++state.revisionChat;
    setLoading(true);
    try {
      const datos = await apiConversacion('/reiniciar', 'POST');
      if (revision !== state.revisionChat) return null;
      state.conversacion = datos.id;
      state.contextoComercial = null;
      elements.chatMessages.replaceChildren();
      const {historial, ultima_respuesta, propuesta, preferencias} = datos.memoria;
      for (const turno of historial) {
        agregarMensajeChat('user', turno.cliente);
        agregarMensajeChat('bot', turno.asistente);
      }
      if (!historial.length) agregarMensajeChat('bot', '¡Hola! ¿En qué puedo ayudarte? Podemos armar una PC, buscar componentes compatibles o mejorar tu equipo actual.');
      const respuesta = ultima_respuesta?.minimo_catalogo_centimos != null
        ? ultima_respuesta : propuesta;
      if (respuesta) mostrarResumen(respuesta, state.tenant, state.peticiones.signal);
      else elements.proformaView.innerHTML = proformaOriginal;
      if (preferencias.etapa === 'cotizacion') {
        elements.proformaView.querySelector('.continuar-cotizacion')?.remove();
      }
      return datos.id;
    } finally {
      if (revision === state.revisionChat) setLoading(false);
    }
  }

  function setupChat() {
    if (esCliente) elements.chatInput.setAttribute('aria-describedby', 'aviso-chat');
    elements.chatForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      const texto = elements.chatInput.value.trim();
      if (!texto || !state.tenant || elements.btnSend.disabled) return;

      if (esCliente && !state.conversacion) {
        try {
          if (!await iniciarChat()) return;
        } catch (error) {
          if (error.name !== 'AbortError') agregarMensajeChat('bot', error.message);
          return;
        }
      }
      elements.chatInput.value = '';
      agregarMensajeChat('user', texto);

      const payload = {
        mensaje: texto,
        canal: 'web',
        tenant_id: state.tenant,
        contexto: state.contextoComercial || null,
      };

      await procesarPeticion(payload);
    });
  }

  function actualizarContextoComercial(mensajeUsuario) {
    const texto = (mensajeUsuario || '').toLowerCase();
    if (texto.includes('rtx')) {
      state.contextoComercial = 'rtx';
    } else if (texto.includes('radeon') || texto.includes('rx 6') || texto.includes('rx 7')) {
      state.contextoComercial = 'radeon';
    } else if (texto.includes('gpu') || texto.includes('grafica') || texto.includes('tarjeta de video')) {
      state.contextoComercial = 'gpu';
    } else if (texto.includes('cpu') || texto.includes('procesador') || texto.includes('ryzen') || texto.includes('intel') || texto.includes('core i')) {
      state.contextoComercial = 'cpu';
    } else if (texto.includes('ram') || texto.includes('memoria')) {
      state.contextoComercial = 'ram';
    } else if (texto.includes('ssd') || texto.includes('nvme') || texto.includes('disco') || texto.includes('almacenamiento')) {
      state.contextoComercial = 'ssd';
    } else if (texto.includes('fuente') || texto.includes('psu') || texto.includes('poder')) {
      state.contextoComercial = 'fuente';
    } else if (texto.includes('placa') || texto.includes('motherboard') || texto.includes('b550') || texto.includes('b650') || texto.includes('b760') || texto.includes('a520')) {
      state.contextoComercial = 'placa';
    } else if (texto.includes('case') || texto.includes('gabinete')) {
      state.contextoComercial = 'gabinete';
    } else if (texto.includes('cooler') || texto.includes('refrigeracion') || texto.includes('disipador')) {
      state.contextoComercial = 'refrigeracion';
    }
  }

  async function procesarPeticion(payload) {
    const signal = state.peticiones.signal;
    setLoading(true);
    const revision = state.revisionChat;
    const ruta = esCliente && state.conversacion
      ? `${rutaConversaciones}/${state.conversacion}/turnos` : undefined;
    const respuesta = await Api.enviarConsulta(
      ruta ? {mensaje: payload.mensaje} : payload, signal, ruta, payload.tenant_id
    );
    if (signal.aborted || revision !== state.revisionChat) return;
    setLoading(false);
    state.lastResponse = respuesta.data;
    const datos = respuesta.data;
    if (respuesta.ok && datos.status !== 'bloqueado') {
      actualizarContextoComercial(payload.mensaje);
    }
    if (esCliente && datos.asistente_proveedor) {
      const indicador = document.querySelector('#estado-asistente');
      indicador.textContent = {
        groq: 'Respuesta con Groq',
        local: 'Catálogo local',
        contingencia: 'Atención local · Groq no utilizado',
      }[datos.asistente_proveedor];
    }
    agregarMensajeChat('bot', datos.mensaje, datos);

    // Actualizar proforma
    mostrarResumen(datos, payload.tenant_id, signal);
    return datos;
  }

  function mostrarResumen(datos, tenant, signal) {
    if (esCliente && !datos.cotizacion && datos.intencion === 'informacion'
        && datos.status === 'completado'
        && elements.proformaView.querySelector('.continuar-cotizacion')) return;
    renderProforma(datos);
    if (esCliente && datos.cotizacion && datos.rango_propuesto && !datos.cotizacion.sobre_presupuesto) {
      const boton = document.createElement('button');
      boton.type = 'button';
      boton.className = 'btn-primary continuar-cotizacion';
      boton.textContent = 'Continuar con esta propuesta';
      const estado = document.createElement('p');
      estado.setAttribute('role', 'status');
      boton.addEventListener('click', async () => {
        boton.disabled = true;
        try {
          const seleccion = Object.fromEntries(datos.cotizacion.lineas.map(
            linea => [linea.sku, linea.cantidad]
          ));
          if (state.conversacion) await apiConversacion('/' + state.conversacion + '/cotizacion', 'POST');
          else await guardarPropuesta(tenant, seleccion, datos.rango_propuesto, signal);
          if (!signal.aborted) document.querySelector('[data-modulo=cotizaciones]').click();
        } catch (error) {
          if (!signal.aborted) estado.textContent = error.message;
        } finally {
          boton.disabled = false;
        }
      });
      elements.proformaView.append(boton, estado);
    }
  }

  async function guardarPropuesta(tenant, seleccion, rango, signal) {
    const respuesta = await fetch(Api.url('/plataforma/procesos'), {
      method: 'POST', credentials: 'include', signal,
      headers: {'Content-Type': 'application/json', 'X-Veltri-Tenant': tenant},
      body: JSON.stringify({seleccion, ...(rango ? {rango} : {})}),
    });
    if (!respuesta.ok) throw new Error('No se pudo registrar la propuesta. Intenta nuevamente.');
  }

  function setLoading(cargando) {
    if (cargando) {
      elements.typingIndicator.classList.add('active');
      elements.btnSend.disabled = true;
      elements.chatInput.readOnly = true;
    } else {
      elements.typingIndicator.classList.remove('active');
      elements.btnSend.disabled = false;
      elements.chatInput.readOnly = false;
      if (!portal || (esCliente && state.activeTab === 'console')) {
        elements.chatInput.focus();
      }
    }

    elements.chatMessages.scrollTop = elements.chatMessages.scrollHeight;
  }

  function agregarMensajeChat(remitente, texto, metadata = null) {
    const msgDiv = document.createElement('div');
    msgDiv.className = `chat-message ${remitente}`;

    let statusHtml = '';
    if (metadata && metadata.status) {
      const statusNombre = esCliente && metadata.cotizacion ? 'Estimación sintética'
        : metadata.status.replace('_', ' ');
      statusHtml = `<span class="status-badge ${metadata.status}">${statusNombre}</span>`;
    }

    msgDiv.innerHTML = `
      <div class="msg-header">
        <span class="msg-sender">${remitente === 'user' ? 'Cliente' : 'Veltri AI'}</span>
        ${statusHtml}
      </div>
      <div class="msg-body">${escapeHtml(texto)}</div>
    `;

    elements.chatMessages.appendChild(msgDiv);
    elements.chatMessages.scrollTop = elements.chatMessages.scrollHeight;
  }

  // =========================================================================
  // Renderizado de Proforma Formal
  // =========================================================================
  function datosSaldo(centimos) {
    return centimos == null ? '' : `<p>Presupuesto restante: ${Api.formatearSoles(centimos)}</p>`;
  }

  function renderProforma(data) {
    if (!data) return;

    elements.btnViewJson.disabled = false;

    // Caso de bloqueo de seguridad (CP-2)
    if (data.status === 'bloqueado') {
      elements.proformaView.innerHTML = `
        <div class="proforma-banner danger">
          ${Icons.shieldCheck(24)}
          <div>
            <strong>Solicitud bloqueada por guarda de seguridad</strong>
            <p>Se detectaron patrones de inyección o datos personales no autorizados. Evento archivado en DLQ técnica local.</p>
          </div>
        </div>
        <div class="empty-state">
          <div class="empty-state-icon">${Icons.xCircle(48)}</div>
          <p>No se genera proforma ni se procesan componentes para entradas no seguras.</p>
        </div>
      `;
      return;
    }

    // Caso cotización válida o con pendientes (CP-1, CP-7)
    if (data.cotizacion) {
      const c = data.cotizacion;
      const resumen = c.tecnico.sin_conflictos_datos
        ? 'Sin conflictos detectados en el catálogo sintético.'
        : 'La selección requiere ajustes de compatibilidad.';
      const maximo = data.rango_propuesto?.maximo_centimos;
      const minimo = data.rango_propuesto?.minimo_centimos;
      const presupuesto = maximo != null ? `Presupuesto máximo: ${Api.formatearSoles(maximo)}`
        : minimo ? `Presupuesto desde ${Api.formatearSoles(minimo)}` : '';
      const saldo = datosSaldo(data.presupuesto_restante_centimos);
      const bannerHtml = `
        <div class="proforma-banner warning">
          ${Icons.alertTriangle(20)}
          <div>
            <strong>${esCliente ? 'Estimación del catálogo' : 'Propuesta pendiente de revisión técnica'}</strong>
            <p>${esCliente ? resumen : escapeHtml(data.mensaje)}</p>
            ${presupuesto ? `<p>${presupuesto}</p>` : ''}
            ${saldo}
          </div>
        </div>
      `;

      const lineas = Array.isArray(c.lineas) ? c.lineas : [];
      let lineasHtml = lineas.length > 0 ? lineas.map((l) => `
        <tr>
          <td><code class="sku-text">${escapeHtml(l.sku)}</code></td>
          <td>${escapeHtml((l.sku || '').replace(/-/g, ' '))}</td>
          <td class="tabular-nums" style="text-align: center;">${l.cantidad || 1}</td>
          <td class="tabular-nums" style="text-align: right;">${Api.formatearSoles(l.precio_unitario_centimos)}</td>
          <td class="tabular-nums" style="text-align: right;">${Api.formatearSoles(l.subtotal_centimos)}</td>
          <td>${c.stock.faltantes.some((f) => f.sku === l.sku) ? 'Insuficiente' : 'Disponible'}</td>
        </tr>
      `).join('') : `
        <tr>
          <td colspan="6" style="text-align: center; color: var(--text-muted); padding: var(--space-4);">
            Configuración armada dentro del presupuesto (${Api.formatearSoles(c.total_centimos)}).
          </td>
        </tr>
      `;

      elements.proformaView.innerHTML = `
        ${bannerHtml}
        <div class="proforma-table-wrap">
          <table class="proforma-table">
            <thead>
              <tr>
                <th>SKU</th>
                <th>Componente</th>
                <th style="text-align: center;">Cant</th>
                <th style="text-align: right;">P. Unit</th>
                <th style="text-align: right;">Subtotal</th>
                <th>Stock</th>
              </tr>
            </thead>
            <tbody>
              ${lineasHtml}
            </tbody>
          </table>
        </div>
        <div class="proforma-totals">
          <div class="total-row grand-total">
            <span>Total Estimado</span>
            <span class="tabular-nums">${Api.formatearSoles(c.total_centimos)}</span>
          </div>
        </div>
      `;
      return;
    }


    // Caso stock insuficiente (CP-3)
    if (data.stock && data.stock.faltantes && data.stock.faltantes.length > 0) {
      const faltantes = data.stock.faltantes.map(({ sku }) => {
        const opciones = (data.alternativas?.[sku] || []).map(escapeHtml).join(', ');
        return `<p>El SKU <code>${escapeHtml(sku)}</code> no cuenta con unidades inmediatas.</p>
          ${opciones ? `<p>Alternativas del catálogo: ${opciones}.</p>` : ''}`;
      }).join('');
      elements.proformaView.innerHTML = `
        <div class="proforma-banner warning">
          ${Icons.alertTriangle(20)}
          <div>
            <strong>Componente sin stock disponible</strong>
            ${faltantes}
          </div>
        </div>
      `;
      return;
    }

    // Caso presupuesto insuficiente (CP-4)
    if (data.motivos && data.motivos.includes('sin_configuracion_en_rango')) {
      elements.proformaView.innerHTML = `
        <div class="proforma-banner warning">
          ${Icons.alertTriangle(20)}
          <div>
            <strong>Presupuesto insuficiente para la configuración solicitada</strong>
            <p>No existe configuración válida en catálogo que cumpla con los requisitos dentro del monto indicado.</p>
            ${Number.isSafeInteger(data.minimo_catalogo_centimos)
              ? `<p>Mínimo del catálogo sintético: ${Api.formatearSoles(data.minimo_catalogo_centimos)}.</p>` : ''}
          </div>
        </div>
      `;
      return;
    }

    // Caso pago no conciliado (CP-5)
    if (data.pago) {
      elements.proformaView.innerHTML = `
        <div class="proforma-banner warning">
          ${Icons.alertTriangle(20)}
          <div>
            <strong>Comparación de Pago — No Conciliado</strong>
            <p>El importe declarado no acredita un pago bancario real. Requiere validación de comprobante.</p>
          </div>
        </div>
        <div class="proforma-totals">
          <div class="total-row">
            <span>Total declarado de orden</span>
            <span class="tabular-nums">${Api.formatearSoles(data.pago.total_centimos)}</span>
          </div>
          <div class="total-row">
            <span>Monto pagado reportado</span>
            <span class="tabular-nums">${Api.formatearSoles(data.pago.pagado_centimos)}</span>
          </div>
          <div class="total-row grand-total">
            <span>Diferencia</span>
            <span class="tabular-nums">${Api.formatearSoles(data.pago.diferencia_centimos)}</span>
          </div>
        </div>
      `;
      return;
    }

    // Caso pedido borrador demo (CP-6)
    if (data.pedido) {
      const p = data.pedido;
      elements.proformaView.innerHTML = `
        <div class="proforma-banner success">
          ${Icons.checkCircle(20)}
          <div>
            <strong>Borrador de demostración registrado (${p.duplicado ? 'Duplicado detectado' : 'Nuevo registro'})</strong>
            <p>Hash SHA-256 idempotente generado sin marcas temporales ni datos privados.</p>
          </div>
        </div>
        <div class="proforma-totals">
          <div class="total-row">
            <span>Clave SHA-256</span>
            <code class="sku-text" style="font-size: 0.6875rem;">${escapeHtml(p.pedido.clave)}</code>
          </div>
          <div class="total-row">
            <span>Registros creados en esta solicitud</span>
            <span class="tabular-nums">${p.registros_creados}</span>
          </div>
          <div class="total-row grand-total">
            <span>Estado del borrador</span>
            <span class="status-badge revision_humana">borrador demo</span>
          </div>
        </div>
      `;
      return;
    }

    // Estado informativo general
    elements.proformaView.innerHTML = `
      <div class="proforma-banner">
        ${Icons.info(20)}
        <div>
          <strong>Consulta informativa procesada</strong>
          <p>${escapeHtml(data.mensaje)}</p>
        </div>
      </div>
    `;
  }

  // =========================================================================
  // Modal "Ver JSON"
  // =========================================================================
  function setupModals() {
    elements.btnViewJson.addEventListener('click', () => {
      if (!state.lastResponse) return;
      elements.jsonContent.textContent = JSON.stringify(state.lastResponse, null, 2);
      elements.jsonModal.classList.add('active');
    });

    elements.btnCloseModal.addEventListener('click', () => {
      elements.jsonModal.classList.remove('active');
    });

    elements.btnCopyJson.addEventListener('click', async () => {
      if (!state.lastResponse) return;
      await navigator.clipboard.writeText(JSON.stringify(state.lastResponse, null, 2));
      elements.btnCopyJson.textContent = '¡Copiado!';
      setTimeout(() => {
        elements.btnCopyJson.textContent = 'Copiar JSON';
      }, 1500);
    });

    // Cerrar modal al hacer clic en el backdrop
    elements.jsonModal.addEventListener('click', (e) => {
      if (e.target === elements.jsonModal) {
        elements.jsonModal.classList.remove('active');
      }
    });

  }



  // =========================================================================
  // Catálogo de Hardware
  // =========================================================================
  function setupCatalogo() {
    if (elements.catalogoSearch) {
      elements.catalogoSearch.addEventListener('input', (e) => {
        state.catalogoQuery = (e.target.value || '').trim().toLowerCase();
        renderizarCatalogo();
      });
    }

    if (elements.catFilterBtns) {
      elements.catFilterBtns.forEach((btn) => {
        btn.addEventListener('click', () => {
          elements.catFilterBtns.forEach((b) => b.classList.remove('active'));
          btn.classList.add('active');
          state.catFiltro = btn.dataset.cat || 'todas';
          renderizarCatalogo();
        });
      });
    }
  }

  async function cargarYRenderizarCatalogo() {
    if (!state.tenant) return;
    if (!state.catalogo) {
      if (elements.catalogoGrid) {
        elements.catalogoGrid.innerHTML = `
          <div style="grid-column: 1 / -1; text-align: center; padding: var(--space-8); color: var(--text-muted);">
            Cargando inventario de catálogo en tiempo real...
          </div>
        `;
      }
      const signal = state.peticiones.signal;
      const data = await Api.obtenerCatalogo(state.tenant, signal);
      if (signal.aborted) return;
      if (data && data.categorias) {
        const todos = [];
        Object.entries(data.categorias).forEach(([cat, items]) => {
          items.forEach((item) => {
            todos.push({
              ...item,
              categoria: item.categoria || cat,
            });
          });
        });
        state.catalogo = todos;
      } else {
        state.catalogo = [];
      }
    }
    renderizarCatalogo();
  }

  function formatearEspecificaciones(item) {
    if (!item.especificaciones) return '';
    const esp = item.especificaciones;
    const partes = [];
    if (esp.socket) partes.push(`Socket: ${esp.socket}`);
    if (esp.potencia_diseno_w) partes.push(`TDP: ${esp.potencia_diseno_w}W`);
    if (esp.potencia_w) partes.push(`Potencia: ${esp.potencia_w}W`);
    if (esp.capacidad_gb) partes.push(`Capacidad: ${esp.capacidad_gb} GB`);
    if (esp.tipo_ddr) partes.push(`Tipo: DDR${esp.tipo_ddr}`);
    if (esp.vram_gb) partes.push(`VRAM: ${esp.vram_gb} GB`);
    if (esp.factor_forma) partes.push(`Formato: ${esp.factor_forma}`);
    if (esp.formato) partes.push(`Formato: ${esp.formato}`);
    if (esp.eficiencia) partes.push(`Certif: ${esp.eficiencia}`);
    if (esp.certificacion) partes.push(`Certif: ${esp.certificacion}`);
    return partes.length > 0 ? partes.join(' • ') : '';
  }

  function renderizarCatalogo() {
    if (!elements.catalogoGrid) return;
    if (!state.catalogo || state.catalogo.length === 0) {
      elements.catalogoGrid.innerHTML = `
        <div class="empty-state" style="grid-column: 1 / -1;">
          <div class="empty-state-icon">${Icons.xCircle(48)}</div>
          <p>No se pudo cargar el catálogo o no hay componentes registrados.</p>
        </div>
      `;
      return;
    }

    const filtro = state.catFiltro;
    const query = state.catalogoQuery;

    const filtrados = state.catalogo.filter((item) => {
      if (filtro !== 'todas' && item.categoria !== filtro) {
        return false;
      }
      if (query) {
        const textoBusqueda = `${item.sku} ${item.nombre || ''} ${item.categoria} ${JSON.stringify(item.especificaciones || {})}`.toLowerCase();
        if (!textoBusqueda.includes(query)) {
          return false;
        }
      }
      return true;
    });

    if (filtrados.length === 0) {
      elements.catalogoGrid.innerHTML = `
        <div class="empty-state" style="grid-column: 1 / -1;">
          <div class="empty-state-icon">${Icons.alertTriangle(48)}</div>
          <p>No se encontraron componentes que coincidan con "${escapeHtml(query)}" en la categoría seleccionada.</p>
        </div>
      `;
      return;
    }

    elements.catalogoGrid.innerHTML = filtrados.map((item) => {
      const stock = item.stock || 0;
      const specsText = formatearEspecificaciones(item);
      const stockBadge = stock > 0
        ? `<span class="stock-tag ok">${Icons.check(12)} ${stock} unid.</span>`
        : `<span class="stock-tag missing">${Icons.x(12)} Agotado</span>`;

      return `
        <div class="component-card">
          <div>
            <div class="card-top">
              <span class="card-cat-badge">${escapeHtml(item.categoria)}</span>
              ${stockBadge}
            </div>
            <strong>${escapeHtml(item.nombre || item.sku)}</strong>
            <div class="card-sku">${escapeHtml(item.sku)}</div>
            ${specsText ? `<div class="card-specs">${escapeHtml(specsText)}</div>` : ''}
          </div>
          <div class="card-price-row">
            <span class="card-price">${Api.formatearSoles(item.precio_centimos)}</span>
            <span style="font-size: 0.75rem; color: var(--text-muted);">Precio sintético</span>
          </div>
          <button class="card-btn-query" data-sku="${escapeHtml(item.sku)}" aria-label="Consultar precio y stock de ${escapeHtml(item.sku)} en consola comercial">
            ${Icons.message(14)} Consultar en Chat
          </button>
        </div>
      `;
    }).join('');

    elements.catalogoGrid.querySelectorAll('.card-btn-query').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const sku = btn.dataset.sku;
        const tabConsoleBtn = document.querySelector('.tab-btn[data-tab="console"]');
        if (tabConsoleBtn) {
          tabConsoleBtn.click();
        }
        const pregunta = `¿Cuál es el precio y stock disponible de ${sku}?`;
        elements.chatInput.value = pregunta;
        agregarMensajeChat('user', pregunta);
        const payload = {
          mensaje: pregunta,
          canal: 'web',
          tenant_id: state.tenant,
          contexto: state.contextoComercial || null,
        };
        await procesarPeticion(payload);
      });
    });
  }

  // Utilidad de sanitización
  function setupEmpresas() {
    const formulario = document.getElementById('sesion-local');
    const accesoAdministrativo = document.getElementById('acceso-administrativo');
    const selector = document.getElementById('empresa-activa');
    const espacio = document.getElementById('espacio-empresa');
    const gestion = document.getElementById('gestion-empresa');
    const panel = document.getElementById('panel-empresas');
    const mensaje = document.getElementById('estado-sesion');
    const titulo = document.querySelector('.brand-title');
    const marca = document.querySelector('.brand-icon');
    const logoOriginal = [...marca.childNodes];
    let empresas = [];
    let general = false;
    let modoDemo = false;
    const salir = document.getElementById('salir-local');
    const registro = document.getElementById('registro-cliente');
    const notificaciones = document.getElementById('notificaciones-cliente');
    let ultimaNotificacion = '';
    let cargaGestion = 0;
    const conexion = document.getElementById('conexion-portales');
    const estadoConexion = document.getElementById('estado-conexion');
    const reintentar = document.getElementById('reintentar-conexion');
    accesoAdministrativo.hidden = Boolean(Api.portal);
    if (Api.portal) {
      const nombre = esCliente ? 'Portal del cliente' : 'Panel del personal';
      document.title = `${nombre} · Veltri Tecnologic`;
      document.querySelector('.brand-subtitle').textContent = nombre;
      accesoAdministrativo.open = false;
      registro.hidden = true;
      salir.hidden = true;
      conexion.hidden = false;
      panel.querySelector('summary').textContent = esCliente ? 'Mis solicitudes y pedidos' : 'Dashboard comercial';
      document.querySelector('.nav-tabs').hidden = true;
    }

    async function api(ruta, method = 'GET', datos, tenant = state.tenant, signal) {
      const cabeceras = { 'Content-Type': 'application/json' };
      if (tenant) cabeceras['X-Veltri-Tenant'] = tenant;
      const respuesta = await fetch(Api.url('/plataforma' + ruta), {
        method, credentials: 'include', headers: cabeceras, signal,
        body: datos ? JSON.stringify(datos) : undefined,
      });
      if (!respuesta.ok) {
        const error = new Error(`Operación rechazada (${respuesta.status}).`);
        error.status = respuesta.status;
        throw error;
      }
      return respuesta.json();
    }

    function cambiarEmpresa(id) {
      state.peticiones.abort();
      state.peticiones = new AbortController();
      const empresa = empresas.find((item) => item.id === id);
      state.tenant = empresa?.activa ? id : null;
      state.contextoComercial = null;
      state.conversacion = null;
      state.revisionChat += 1;
      if (esCliente) document.querySelector('#estado-asistente').textContent = 'Canal web';
      state.lastResponse = null;
      state.catalogo = null;
      state.catalogoQuery = '';
      state.catFiltro = 'todas';
      elements.catalogoSearch.value = '';
      elements.catFilterBtns.forEach((btn) => {
        btn.classList.toggle('active', btn.dataset.cat === 'todas');
        btn.setAttribute('aria-pressed', String(btn.dataset.cat === 'todas'));
      });
      elements.catalogoGrid.replaceChildren();
      elements.chatMessages.replaceChildren();
      elements.chatInput.value = '';
      elements.proformaView.innerHTML = proformaOriginal;
      elements.btnViewJson.disabled = true;
      elements.jsonContent.textContent = '';
      elements.jsonModal.classList.remove('active');
      setLoading(false);
      document.querySelector('.nav-tabs').hidden = portal || !state.tenant;
      const vista = state.tenant && !esPersonal ? state.activeTab : null;
      elements.views.forEach((seccion) => {
        seccion.classList.toggle('active', seccion.id === `view-${vista}`);
      });
      gestion.replaceChildren();
      titulo.textContent = empresa?.nombre || 'Veltri Tecnologic';
      document.getElementById('descripcion-empresa').textContent = empresa
        ? [empresa.descripcion, ...empresa.servicios].join(' · ')
        : 'Selecciona una empresa o registra una nueva.';
      if (empresa?.logo_png) {
        const img = document.createElement('img');
        img.alt = '';
        img.src = 'data:image/png;base64,' + empresa.logo_png;
        marca.replaceChildren(img);
      } else {
        marca.replaceChildren(...(empresa ? [empresa.logo] : logoOriginal));
      }
      marca.style.setProperty('--empresa-color', empresa?.color || 'transparent');
      espacio.style.setProperty('--empresa-secundario', empresa?.color_secundario || 'transparent');
      if (state.tenant) {
        agregarMensajeChat('bot', `Bienvenido a ${empresa.nombre}. Consulta precios, stock o políticas.`);
        if (state.activeTab === 'catalogo') cargarYRenderizarCatalogo();
      }
      if (portal) actualizarVistaPortal();
      if (panel.open && !panel.hidden) cargarGestion();
      ultimaNotificacion = '';
      if (!portal) notificaciones.hidden = true;
      if (esCliente && state.tenant) {
        cargarNotificaciones();
        iniciarChat().catch(error => {
          if (error.name !== 'AbortError') agregarMensajeChat('bot', error.message);
        });
      }
    }

    async function cargarEmpresas(id, signal) {
      const datos = await api('/empresas', 'GET', undefined, null, signal);
      if (signal?.aborted) return;
      empresas = datos.empresas;
      general = datos.general;
      modoDemo = false;
      Api.endpoint = '/consulta';
      Api.endpointCatalogo = '/catalogo';
      selector.replaceChildren(new Option('Selecciona', ''));
      empresas.forEach(({id, nombre, activa}) => {
        selector.add(new Option(activa ? nombre : `${nombre} (inactiva)`, id));
      });
      selector.disabled = !empresas.length;
      selector.value = id ?? empresas.find((empresa) => empresa.activa)?.id ?? '';
      accesoAdministrativo.hidden = true;
      salir.hidden = Boolean(Api.portal);
      panel.hidden = false;
      espacio.hidden = false;
      if (esPersonal && !portal) panel.open = true;
      cambiarEmpresa(selector.value);
    }

    selector.addEventListener('change', () => cambiarEmpresa(selector.value));
    panel.addEventListener('toggle', () => { if (!portal && panel.open) cargarGestion(); });
    panel.addEventListener('veltri:modulo', cargarGestion);
    formulario.addEventListener('submit', async (e) => {
      e.preventDefault();
      const credenciales = Object.fromEntries(new FormData(formulario));
      try {
        await api('/sesion', 'POST', credenciales);
        formulario.reset();
        mensaje.textContent = '';
        await cargarEmpresas();
      } catch (error) {
        mensaje.textContent = error.message;
      }
    });
    registro.addEventListener('click', async () => {
      if (!formulario.reportValidity()) return;
      const credenciales = Object.fromEntries(new FormData(formulario));
      registro.disabled = true;
      try {
        await api('/registro', 'POST', credenciales);
        await api('/sesion', 'POST', credenciales);
        formulario.reset();
        mensaje.textContent = '';
        await cargarEmpresas();
      } catch (error) {
        mensaje.textContent = error.status === 409 ? 'El usuario ya está registrado.' : error.message;
      } finally {
        registro.disabled = false;
      }
    });
    salir.addEventListener('click', async () => {
      try {
        await api('/sesion', 'DELETE');
        cambiarEmpresa('');
        location.reload();
      } catch (error) {
        document.getElementById('descripcion-empresa').textContent = error.message;
      }
    });

    async function cargarNotificaciones() {
      if (!state.tenant) return;
      const { signal } = state.peticiones;
      try {
        const datos = await api('/notificaciones', 'GET', undefined, state.tenant, signal);
        if (signal.aborted) return;
        const nuevas = datos.notificaciones;
        const marca = nuevas.map(n => `${n.proceso}:${n.version}`).join(',');
        if (marca === ultimaNotificacion && nuevas.length) return;
        ultimaNotificacion = marca;
        document.getElementById('estado-notificaciones').textContent = nuevas.length
          ? `${nuevas.length} actualizaciones recientes` : 'Todavía no hay notificaciones.';
        document.getElementById('lista-notificaciones').replaceChildren(...nuevas.map(n => {
          const item = document.createElement('li');
          item.textContent = `${n.proceso.slice(0, 8)} · ${etiquetasProceso[n.estado]} · ${new Date(n.fecha * 1000).toLocaleString()}`;
          return item;
        }));
      } catch {
        if (!signal.aborted) {
          document.getElementById('estado-notificaciones').textContent = 'No se pudieron cargar las notificaciones.';
        }
      }
    }
    if (esCliente) {
      setInterval(() => {
        if (!document.hidden && state.activeTab === 'avisos') cargarNotificaciones();
      }, 10000);
      notificaciones.addEventListener('veltri:avisos', cargarNotificaciones);
    }

    async function cargarGestion() {
      const carga = ++cargaGestion;
      const { signal } = state.peticiones;
      const empresa = empresas.find((item) => item.id === selector.value);
      const tenant = state.tenant;
      const puedeGestionar = general || empresa?.rol === 'administrador';
      gestion.replaceChildren();
      if (general) editorEmpresa(null, 'Registrar empresa');
      if (puedeGestionar && empresa && (!portal || state.activeTab === 'configuracion')) {
        editorEmpresa(empresa, 'Configurar empresa');
      }
      if (!tenant || modoDemo) return;
      if (!Api.portal) editor('Registrar borrador de prueba', [
        ['sku', 'SKU del catálogo', 'text'], ['cantidad', 'Cantidad', 'number', 1],
      ], async ({sku, cantidad}) => {
        if (!Number.isSafeInteger(Number(cantidad)) || Number(cantidad) < 1) {
          throw new Error('Ingresa una cantidad entera positiva.');
        }
        const mensaje = 'Solicitar borrador de demostración';
        document.getElementById('tab-console').click();
        agregarMensajeChat('user', mensaje);
        const datos = await procesarPeticion({
          mensaje, canal: 'web', tenant_id: tenant,
          parametros: { tipo: 'pedido', confirmar_borrador: true,
            solicitud: { cliente: 'demo_cliente', canal: 'web', seleccion: {[sku.trim()]: Number(cantidad)} },
          },
        });
        if (!signal.aborted && !datos?.pedido) throw new Error(datos?.mensaje || 'Borrador no disponible.');
        if (!signal.aborted) cargarGestion();
      });
      const modulo = state.activeTab;
      if (portal && modulo === 'configuracion') return;
      const progreso = document.createElement('p');
      progreso.setAttribute('role', 'status');
      progreso.textContent = 'Cargando información de la empresa…';
      if (portal) gestion.append(progreso);
      try {
        const [historial, catalogo, miembros, procesos] = await Promise.all([
          !portal || ['dashboard', 'revision'].includes(modulo)
            ? api('/historial', 'GET', undefined, tenant, signal) : null,
          puedeGestionar && (!portal || modulo === 'inventario') ? Api.obtenerCatalogo(tenant, signal) : null,
          puedeGestionar && !portal ? api('/miembros', 'GET', undefined, tenant, signal) : null,
          !portal || modulo !== 'inventario' ? api('/procesos', 'GET', undefined, tenant, signal) : null,
        ]);
        if (signal.aborted || carga !== cargaGestion) return;
        progreso.remove();
        if (procesos) mostrarProcesos(procesos.procesos, tenant, signal, puedeGestionar);
        if (catalogo) {
          const productos = Object.values(catalogo.categorias).flat();
          if (portal) mostrarInventario(productos);
          editorProductos(productos);
        }
        if (miembros) editorMiembros(miembros);
        if (historial) mostrarHistorial(historial, empresa.rol);
        if (esCliente) cargarNotificaciones();
      } catch (error) {
        progreso.remove();
        if (!signal.aborted && carga === cargaGestion) gestion.append(error.message);
      }
    }

    function editor(nombre, campos, enviar, destino = gestion) {
      const form = document.createElement('form');
      const detalle = document.createElement('details');
      const titulo = document.createElement('summary');
      titulo.textContent = nombre;
      detalle.append(titulo, form);
      const controles = {};
      const status = document.createElement('p');
      status.setAttribute('role', 'status');
      campos.forEach(([clave, etiqueta, tipo, valor, opciones]) => {
        const label = document.createElement('label');
        label.textContent = etiqueta;
        const input = document.createElement(tipo === 'textarea' || tipo === 'select' ? tipo : 'input');
        if (tipo === 'select') opciones.forEach(([id, nombre]) => input.add(new Option(nombre, id)));
        if (input instanceof HTMLInputElement) input.type = tipo;
        input.name = clave;
        input.required = !['checkbox', 'file'].includes(tipo);
        if (tipo === 'file') input.accept = 'image/png';
        if (tipo === 'checkbox') input.checked = valor;
        else if (tipo !== 'file') input.value = valor ?? '';
        label.append(input);
        controles[clave] = input;
        form.append(label);
      });
      const guardar = document.createElement('button');
      guardar.className = 'btn-primary';
      guardar.textContent = 'Guardar';
      form.append(guardar, status);
      form.addEventListener('submit', async (e) => {
        e.preventDefault();
        guardar.disabled = true;
        try {
          await enviar(Object.fromEntries(new FormData(form)));
          form.querySelectorAll('input[type=password]').forEach((input) => { input.value = ''; });
          status.textContent = 'Guardado.';
        } catch (error) {
          status.textContent = error.message;
        } finally {
          guardar.disabled = false;
        }
      });
      destino.append(detalle);
      return controles;
    }

    function mostrarProcesos(procesos, tenant, signal, ventas) {
      const panel = document.createElement('section');
      panel.className = 'procesos-comerciales';
      const titulo = document.createElement('h3');
      titulo.textContent = portal ? (state.activeTab === 'dashboard' ? 'Resumen de expedientes' : 'Expedientes')
        : 'Solicitudes, cotizaciones y pedidos';
      const estadosPorModulo = {
        solicitudes: ['alternativas', 'abastecimiento', 'sin_cotizacion', 'cotizacion_enviada'],
        cotizaciones: esCliente ? Object.keys(etiquetasProceso).filter(e => !estadosPedido.includes(e))
          : ['cotizacion_enviada', 'declinada'],
        abastecimiento: ['abastecimiento'],
        pedidos: estadosPedido,
        revision: ['alternativas', 'sin_cotizacion', 'revision_pago'],
      };
      const estados = portal && estadosPorModulo[state.activeTab];
      const visibles = estados ? procesos.filter(({proceso}) => estados.includes(proceso.estado)) : procesos;
      const actualizar = document.createElement('button');
      actualizar.type = 'button';
      actualizar.className = 'btn-secondary';
      actualizar.textContent = 'Actualizar solicitudes';
      actualizar.addEventListener('click', cargarGestion);
      panel.append(titulo, actualizar);
      if (esPersonal) gestion.prepend(panel);
      else gestion.append(panel);

      const presupuesto = (nombre, registrar, destino, rangoActual = {}) => {
        const controles = editor(nombre, [
          ['minimo', 'Mínimo en soles', 'number', (rangoActual.minimo_centimos || 0) / 100],
          ['maximo', 'Máximo en soles (opcional)', 'number', rangoActual.maximo_centimos == null ? '' : rangoActual.maximo_centimos / 100],
          ...(!portal ? [['seleccion', 'Selección por SKU y cantidad (JSON opcional)', 'textarea', '']] : []),
          ['solo_rtx', 'Solo RTX', 'checkbox', rangoActual.solo_rtx || false],
        ], async ({ minimo, maximo, seleccion, solo_rtx }) => {
          const convertir = soles => Math.round(Number(soles) * 100);
          const rango = {minimo_centimos: convertir(minimo), solo_rtx: Boolean(solo_rtx)};
          if (maximo) rango.maximo_centimos = convertir(maximo);
          let productos = null;
          if (seleccion?.trim()) {
            try { productos = JSON.parse(seleccion); }
            catch { throw new Error('Escribe la selección como un objeto JSON de SKU y cantidad.'); }
          }
          await registrar({rango, seleccion: productos});
          if (!signal.aborted) cargarGestion();
        }, destino);
        controles.maximo.required = false;
        if (controles.seleccion) controles.seleccion.required = false;
        for (const input of [controles.minimo, controles.maximo]) {
          input.min = '0';
          input.step = '0.01';
        }
      };
      if (!esPersonal && (!portal || state.activeTab === 'cotizaciones')) presupuesto('Solicitar cotización', datos =>
        api('/procesos', 'POST', datos, tenant, signal), panel);
      if (!visibles.length) {
        const vacio = document.createElement('p');
        vacio.textContent = 'Aún no hay solicitudes para mostrar.';
        panel.append(vacio);
      }

      if (esPersonal) {
        const resumen = document.createElement('dl');
        resumen.className = 'resumen-comercial';
        for (const [etiqueta, estados] of [
          ['Cotizaciones disponibles', ['cotizacion_enviada']],
          ['Por abastecer', ['abastecimiento']],
          ['Pagos pendientes', ['pago_pendiente', 'revision_pago']],
          ['Pedidos confirmados', ['confirmado']],
        ]) {
          const grupo = document.createElement('div');
          const indicador = document.createElement('dt');
          indicador.textContent = etiqueta;
          const cantidad = document.createElement('dd');
          cantidad.textContent = procesos.filter(p => estados.includes(p.proceso.estado)).length;
          grupo.append(indicador, cantidad);
          resumen.append(grupo);
        }
        if (!portal || state.activeTab === 'dashboard') panel.insertBefore(resumen, actualizar);
        const etiqueta = document.createElement('label');
        etiqueta.textContent = 'Filtrar por estado ';
        const filtro = document.createElement('select');
        filtro.add(new Option('Todos los estados', ''));
        for (const [estado, nombre] of Object.entries(etiquetasProceso)) {
          filtro.add(new Option(nombre, estado));
        }
        const buscar = document.createElement('input');
        buscar.type = 'search';
        buscar.placeholder = 'Buscar expediente o SKU';
        buscar.setAttribute('aria-label', 'Buscar expediente o SKU');
        const filtrar = () => {
          const texto = buscar.value.trim().toLowerCase();
          panel.querySelectorAll('article[data-estado]').forEach(article => {
            article.hidden = Boolean((filtro.value && article.dataset.estado !== filtro.value)
              || (texto && !article.textContent.toLowerCase().includes(texto)));
          });
        };
        filtro.addEventListener('change', filtrar);
        buscar.addEventListener('input', filtrar);
        etiqueta.append(filtro);
        panel.append(etiqueta, buscar);
      }
      for (const {proceso, propia, fecha} of visibles) {
        const item = document.createElement('article');
        item.dataset.estado = proceso.estado;
        const subtitulo = document.createElement('h4');
        subtitulo.textContent = etiquetasProceso[proceso.estado];
        const meta = document.createElement('p');
        meta.textContent = [esCliente ? 'Propuesta' : `Expediente ${proceso.id.slice(0, 8)}`,
          fecha ? new Date(fecha * 1000).toLocaleString('es-PE') : ''].filter(Boolean).join(' · ');
        item.append(subtitulo, meta);
        if (proceso.cotizacion) {
          const total = document.createElement('p');
          total.textContent = `Cotización sintética · ${Api.formatearSoles(proceso.cotizacion.total_centimos)}`;
          const lineas = document.createElement('ul');
          for (const linea of proceso.cotizacion.lineas) {
            const fila = document.createElement('li');
            fila.textContent = `${linea.sku} × ${linea.cantidad} · ${Api.formatearSoles(linea.subtotal_centimos)}`;
            lineas.append(fila);
          }
          const detalle = document.createElement('details');
          const resumen = document.createElement('summary');
          resumen.textContent = 'Ver componentes';
          detalle.append(resumen, lineas);
          item.append(total, detalle);
        }
        if (proceso.minimo_catalogo_centimos !== null || Object.keys(proceso.alternativas).length) {
          const opciones = document.createElement('p');
          opciones.textContent = proceso.minimo_catalogo_centimos !== null
            ? `Mínimo del catálogo: ${Api.formatearSoles(proceso.minimo_catalogo_centimos)}`
            : Object.entries(proceso.alternativas).map(([sku, lista]) =>
              `${sku}: ${lista.join(', ') || 'sin alternativas disponibles'}`).join(' · ');
          item.append(opciones);
        }
        if (proceso.vence_pago && ['pago_pendiente', 'revision_pago'].includes(proceso.estado)) {
          const plazo = document.createElement('p');
          plazo.textContent = `Vencimiento del pago: ${new Date(proceso.vence_pago * 1000).toLocaleString()}`;
          item.append(plazo);
        }
        if (proceso.pago && proceso.pagado_centimos !== null) {
          const pago = document.createElement('p');
          pago.textContent = `Importe esperado: ${Api.formatearSoles(proceso.cotizacion.total_centimos)} · Reportado: ${Api.formatearSoles(proceso.pagado_centimos)} · Diferencia: ${Api.formatearSoles(proceso.pago.diferencia_centimos)}`;
          item.append(pago);
        }
        if (proceso.comprobante) {
          const recibo = document.createElement('p');
          recibo.textContent = `Comprobante sintético · ${proceso.comprobante}`;
          item.append(recibo);
        }
        if (proceso.motivos.length) {
          const motivos = document.createElement('p');
          motivos.textContent = proceso.motivos.map(motivo => motivo.replaceAll('_', ' ')).join(' · ');
          item.append(motivos);
        }
        const estado = document.createElement('p');
        estado.setAttribute('role', 'status');
        const enviar = (accion, datos = {}) => api(
          `/procesos/${proceso.id}/eventos`, 'POST',
          {accion, version: proceso.version, ...datos}, tenant, signal,
        );
        const boton = (etiqueta, accion) => {
          const control = document.createElement('button');
          control.type = 'button';
          control.className = 'btn-secondary';
          control.textContent = etiqueta;
          control.addEventListener('click', async () => {
            control.disabled = true;
            try {
              await enviar(accion);
              if (!signal.aborted) cargarGestion();
            } catch (error) {
              if (!signal.aborted) estado.textContent = error.message;
            } finally {
              control.disabled = false;
            }
          });
          item.append(control);
        };
        if (propia && ['alternativas', 'abastecimiento', 'sin_cotizacion', 'cotizacion_enviada']
          .includes(proceso.estado)) {
          if (proceso.estado === 'cotizacion_enviada') boton('Aceptar cotización', 'aceptar');
          boton('Declinar cotización', 'declinar');
          presupuesto('Modificar presupuesto', requerimiento => enviar('ajustar', {requerimiento}),
            item, proceso.requerimiento.rango);
          if (portal && proceso.seleccion) {
            for (const [sku, alternativas] of Object.entries(proceso.alternativas)) {
              for (const alternativa of alternativas) {
                const control = document.createElement('button');
                control.type = 'button';
                control.className = 'btn-secondary';
                control.textContent = `Probar ${alternativa} en lugar de ${sku}`;
                control.addEventListener('click', async () => {
                  control.disabled = true;
                  try {
                    const seleccion = {...proceso.seleccion, [alternativa]: proceso.seleccion[sku]};
                    delete seleccion[sku];
                    await enviar('ajustar', {requerimiento: {seleccion, rango: proceso.requerimiento.rango}});
                    if (!signal.aborted) cargarGestion();
                  } catch (error) {
                    if (!signal.aborted) estado.textContent = error.message;
                  } finally {
                    control.disabled = false;
                  }
                });
                item.append(control);
              }
            }
          }
        }
        if (ventas && proceso.estado === 'abastecimiento') {
          boton('Comprobar stock actualizado', 'abastecer');
          boton('Marcar abastecimiento inviable', 'sin_abastecimiento');
        }
        if (propia && proceso.estado === 'pago_pendiente') {
          const camposPago = [
            ['soles', 'Importe pagado en soles', 'number', ''],
          ];
          if (esCliente) camposPago.push(['comprobante', 'Referencia sintética (DEMO-LETRAS)', 'text', '']);
          const pago = editor('Reportar pago sintético', camposPago, async ({soles, comprobante}) => {
            await enviar('reportar_pago', {
              pagado_centimos: Math.round(Number(soles) * 100), ...(comprobante && {comprobante}),
            });
            if (!signal.aborted) cargarGestion();
          }, item);
          pago.soles.min = '0';
          pago.soles.step = '0.01';
          if (pago.comprobante) pago.comprobante.pattern = 'DEMO-[A-Z]{4,16}';
        }
        if (ventas && ['pago_pendiente', 'revision_pago'].includes(proceso.estado)) {
          boton('Rechazar pedido', 'rechazar');
        }
        if (ventas && proceso.estado === 'revision_pago') {
          boton('Solicitar regularización', 'observar_pago');
          if (!propia && proceso.pago?.montos_coinciden) {
            const referencia = editor('Validar evidencia sintética y autorizar', [
              ['referencia_pago', 'Referencia sintética (formato DEMO-LETRAS)', 'text', ''],
            ], async datos => {
              await enviar('validar_pago_demo', datos);
              if (!signal.aborted) cargarGestion();
            }, item);
            referencia.referencia_pago.pattern = 'DEMO-[A-Z]{4,16}';
          }
        }
        item.append(estado);
        panel.append(item);
      }
    }

    function editorEmpresa(empresa, titulo) {
      const campos = empresa ? [] : [['id', 'Identificador', 'text']];
      campos.push(
        ['nombre', 'Nombre comercial', 'text', empresa?.nombre],
        ['descripcion', 'Descripción', 'textarea', empresa?.descripcion],
        ['logo', 'Iniciales de la marca', 'text', empresa?.logo],
        ['logo_png', 'Logo PNG opcional (máx. 32 KiB y 256 × 256)', 'file'],
        ['quitar_logo', 'Quitar logo PNG', 'checkbox', false],
        ['color', 'Color principal', 'color', empresa?.color ?? '#2563eb'],
        ['color_secundario', 'Color secundario', 'color', empresa?.color_secundario ?? '#475569'],
        ['servicios', 'Servicios separados por coma', 'text', empresa?.servicios.join(', ')],
        ['politicas', 'Políticas comerciales', 'textarea', empresa?.politicas],
      );
      if (general) campos.push(['activa', 'Empresa activa', 'checkbox', empresa?.activa ?? true]);
      editor(titulo, campos, async ({id = empresa?.id, activa, servicios, logo_png, quitar_logo, ...resto}) => {
        const signal = state.peticiones.signal;
        let imagen = quitar_logo ? null : empresa?.logo_png ?? null;
        if (logo_png.size) {
          if (logo_png.size > 32768) throw new Error('El logo supera 32 KiB.');
          const bytes = new Uint8Array(await logo_png.arrayBuffer());
          imagen = btoa(String.fromCharCode(...bytes));
        }
        if (signal.aborted) return;
        await api('/empresas/' + encodeURIComponent(id), empresa ? 'PUT' : 'POST', {
          ...resto, logo_png: imagen, activa: general ? activa === 'on' : true,
          servicios: servicios.split(',').map((s) => s.trim()).filter(Boolean),
        }, id, signal);
        if (!signal.aborted) await cargarEmpresas(id, signal);
      });
    }

    function mostrarInventario(productos) {
      const filtro = document.createElement('input');
      filtro.type = 'search';
      filtro.className = 'chat-input';
      filtro.placeholder = 'Buscar en inventario';
      filtro.setAttribute('aria-label', 'Buscar en inventario');
      const contenedor = document.createElement('div');
      contenedor.className = 'proforma-table-wrap inventario-tabla';
      const tabla = document.createElement('table');
      tabla.className = 'proforma-table';
      tabla.innerHTML = '<thead><tr><th>SKU</th><th>Componente</th><th>Precio sintético</th>'
        + '<th>Existencias</th></tr></thead><tbody></tbody>';
      const cuerpo = tabla.tBodies[0];
      function mostrar() {
        const busqueda = filtro.value.trim().toLowerCase();
        const coincidencias = productos.filter(p => `${p.sku} ${p.nombre}`.toLowerCase().includes(busqueda));
        cuerpo.innerHTML = coincidencias.map(p => `<tr><td>${escapeHtml(p.sku)}</td>
          <td>${escapeHtml(p.nombre)}</td><td>${Api.formatearSoles(p.precio_centimos)}</td>
          <td>${p.stock}</td></tr>`).join('') || '<tr><td colspan="4">No hay coincidencias.</td></tr>';
      }
      filtro.addEventListener('input', mostrar);
      mostrar();
      contenedor.append(tabla);
      gestion.append(filtro, contenedor);
    }

    function editorProductos(productos) {
      const categorias = ['cpu', 'gpu', 'placa', 'ram', 'ssd', 'fuente', 'gabinete', 'refrigeracion'];
      const controles = editor('Productos, precios e inventario', [
        ['existente', 'Editar producto existente', 'select', '', [
          ['', 'Nuevo'], ...productos.map((p) => [p.sku, p.sku]),
        ]],
        ['sku', 'SKU', 'text'], ['nombre', 'Nombre', 'text'],
        ['categoria', 'Categoría', 'select', 'cpu', categorias.map((id) => [id, id])],
        ['precio_centimos', 'Precio en céntimos', 'number'],
        ['stock', 'Unidades en stock', 'number'],
        ['especificaciones', 'Ficha técnica JSON', 'textarea', '{}'],
      ], async ({existente, sku, precio_centimos, stock, especificaciones, ...datos}) => {
        const signal = state.peticiones.signal;
        await api('/productos/' + encodeURIComponent(sku), 'PUT', {
          ...datos, precio_centimos: Number(precio_centimos), stock: Number(stock),
          especificaciones: JSON.parse(especificaciones),
        }, state.tenant, signal);
        if (!signal.aborted) {
          state.catalogo = null;
          await cargarGestion();
          if (state.activeTab === 'catalogo') cargarYRenderizarCatalogo();
        }
      });
      const retirar = document.createElement('button');
      retirar.type = 'button';
      retirar.textContent = 'Retirar producto seleccionado';
      retirar.disabled = true;
      controles.existente.form.append(retirar);
      controles.existente.required = false;
      retirar.addEventListener('click', async () => {
        const sku = controles.existente.value;
        if (!sku || !window.confirm(`¿Retirar ${sku} del catálogo?`)) return;
        const signal = state.peticiones.signal;
        try {
          await api('/productos/' + encodeURIComponent(sku), 'DELETE', undefined, state.tenant, signal);
          if (!signal.aborted) {
            state.catalogo = null;
            cargarGestion();
            if (state.activeTab === 'catalogo') cargarYRenderizarCatalogo();
          }
        } catch (error) {
          if (!signal.aborted) controles.existente.form.querySelector('[role=status]').textContent = error.message;
        }
      });
      controles.existente.addEventListener('change', () => {
        const producto = productos.find((p) => p.sku === controles.existente.value);
        retirar.disabled = !producto;
        Object.keys(controles).filter((k) => k !== 'existente').forEach((k) => {
          controles[k].value = k === 'especificaciones'
            ? JSON.stringify(producto?.[k] || {}, null, 2) : producto?.[k] ?? (k === 'categoria' ? 'cpu' : '');
        });
      });
    }

    function editorMiembros(miembros) {
      const roles = [['cliente', 'Cliente'], ['operador', 'Operador'], ['administrador', 'Administrador']];
      editor('Crear usuario local', [
        ['usuario', 'Usuario', 'text'], ['clave', 'Contraseña', 'password'],
        ['rol', 'Perfil', 'select', 'cliente', roles],
      ], async (datos) => {
        await api('/miembros', 'POST', datos, state.tenant, state.peticiones.signal);
      });
      editor('Asignar o retirar un permiso', [
        ['usuario', 'Usuario', 'text'],
        ['rol', 'Perfil', 'select', 'cliente', [...roles, ['retirar', 'Retirar acceso']]],
      ], async ({usuario, rol}) => {
        await api('/miembros/' + encodeURIComponent(usuario), 'PUT', {
          rol: rol === 'retirar' ? null : rol,
        }, state.tenant, state.peticiones.signal);
      });
      const p = document.createElement('p');
      p.textContent = miembros.map(({usuario, rol}) => `${usuario} (${rol})`).join(', ');
      gestion.append(p);
    }

    function mostrarHistorial({historial, estadisticas}, rol) {
      const encabezado = document.createElement('h3');
      encabezado.textContent = esCliente ? 'Mi historial' : 'Operaciones de la empresa';
      const totales = document.createElement('p');
      totales.textContent = Object.entries(estadisticas).map(([tipo, total]) => `${tipo}: ${total}`).join(' · ')
        || 'Todavía no hay operaciones.';
      const lista = document.createElement('ul');
      const revisiones = document.createElement('ul');
      historial.forEach(({tipo, id, datos}) => {
        const fila = document.createElement('li');
        fila.textContent = [
          tipo, datos.intencion, datos.estado ?? datos.status,
          datos.cotizacion ? Api.formatearSoles(datos.cotizacion.total_centimos) : '',
          tipo === 'pedido' && !portal ? id : '',
        ].filter(Boolean).join(' · ');
        if (tipo === 'revision' && rol !== 'cliente' && !datos.resolucion) {
          const acciones = {
            rechazar: 'Rechazar revisión', solicitar_correccion: 'Solicitar corrección',
            aprobar_demo: 'Aprobar simulación',
          };
          Object.entries(acciones).forEach(([accion, etiqueta]) => {
            if (accion === 'aprobar_demo' && (datos.decision.bloqueos.length || datos.estado === 'escalada')) return;
            const boton = document.createElement('button');
            boton.textContent = etiqueta;
            boton.addEventListener('click', async () => {
              const signal = state.peticiones.signal;
              try {
                await api('/revisiones/' + id, 'POST', {accion}, state.tenant, signal);
                if (!signal.aborted) cargarGestion();
              } catch (error) {
                if (!signal.aborted) fila.append(error.message);
              }
            });
            fila.append(boton);
          });
        }
        if (esPersonal && tipo === 'revision') revisiones.append(fila);
        else lista.append(fila);
      });
      gestion.append(encabezado, totales, lista);
      if (esPersonal) {
        const bandeja = document.createElement('h3');
        bandeja.textContent = 'Bandeja de revisión humana';
        const vacio = document.createElement('p');
        vacio.textContent = 'Todavía no hay revisiones registradas.';
        gestion.append(bandeja, revisiones.childElementCount ? revisiones : vacio);
      }
    }

    async function conectarPortal() {
      conexion.hidden = false;
      reintentar.hidden = true;
      estadoConexion.textContent = 'Conectando con Veltri…';
      try {
        await api('/sesion-demo', 'POST', undefined, null);
        await cargarEmpresas();
        conexion.hidden = true;
      } catch {
        accesoAdministrativo.hidden = true;
        salir.hidden = true;
        estadoConexion.textContent = 'No se pudo conectar con la demostración local. Comprueba el backend en localhost:8765 y reinicia con --portales.';
        reintentar.hidden = false;
      }
    }
    if (Api.portal) {
      reintentar.addEventListener('click', conectarPortal);
      conectarPortal();
      return;
    }
    cargarEmpresas().catch((error) => {
      if (![401, 404, 405].includes(error.status)) {
        accesoAdministrativo.open = true;
        mensaje.textContent = error.message;
        return;
      }
      modoDemo = true;
      const legado = error.status !== 401;
      if (legado) accesoAdministrativo.hidden = true;
      Api.endpoint = legado ? '/consulta' : '/demo/consulta';
      Api.endpointCatalogo = legado ? '/catalogo' : '/demo/catalogo';
      empresas = [{
        id: 'veltri', activa: true, nombre: 'Veltri Tecnologic', logo: 'VT',
        descripcion: 'Catálogo de demostración con datos sintéticos', servicios: [],
      }];
      selector.replaceChildren(new Option('Veltri Tecnologic', 'veltri'));
      selector.disabled = true;
      salir.hidden = true;
      panel.hidden = true;
      espacio.hidden = false;
      cambiarEmpresa('veltri');
    });
  }

  function escapeHtml(str) {
    if (typeof str !== 'string') return '';
    return str
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  }
});
