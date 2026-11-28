async function mountStage() {
  const controls = document.getElementById('controls')
  const status = document.getElementById('status')
  const category = document.getElementById('material-category')
  const channel = document.getElementById('Stage-Channel')
  const activeStage = document.getElementById('active-stage')
  const useFuel = document.getElementById('Stage-UseFuel')
  const fuelReserve = document.getElementById('Stage-FuelReserve')
  const fuelRow = fuelReserve.closest('[data-field]')
  const searches = [...controls.querySelectorAll('[data-stage-search]')].map(input => ({
    input,
    select: document.getElementById(input.dataset.stageSearch),
  }))
  const fields = [...controls.querySelectorAll('[data-field]')].map(row => ({
    key: row.dataset.field,
    field: row.dataset.field.slice('Stage.'.length),
    input: document.getElementById(row.dataset.field.replace('.', '-')),
    error: row.querySelector('.field-error'),
  }))

  const labels = [...document.querySelectorAll('[data-i18n]')]
  const allKeys = [...new Set([
    ...labels.map(label => label.dataset.i18n),
    'panel.stage.disabled',
    'panel.stage.searchStages',
  ])]
  const panel = globalThis.connectPanel()
  let translationRequest
  let messages = {}

  function renderStage() {
    for (const { input, select } of searches) {
      const query = input.value.trim().toLowerCase()
      for (const option of select.options) {
        const matchesCategory = select.id !== 'Stage-Materials'
          || option.value.startsWith(category.value)
        const matchesSearch = option.textContent.toLowerCase().includes(query)
          || option.value.toLowerCase().includes(query)
        option.hidden = !option.selected && option.value !== '-' && !(matchesCategory && matchesSearch)
      }
    }

    const selected = document.getElementById('Stage-' + channel.value).selectedOptions[0]
    activeStage.textContent = selected && selected.value !== '-'
      ? selected.textContent
      : messages['panel.stage.disabled'] ?? ''
    activeStage.dataset.kind = selected?.value.split('_').slice(0, 2).join('_') ?? ''
    fuelRow.hidden = !useFuel.checked && !fuelReserve.matches('[aria-invalid="true"]')
  }

  async function refreshTranslations({ locale, i18nRevision }) {
    if (translationRequest?.locale === locale && translationRequest.i18nRevision === i18nRevision) return
    const request = { locale, i18nRevision }
    translationRequest = request
    const result = await panel.translate(allKeys)
    if (translationRequest !== request) return

    messages = result.messages
    document.documentElement.lang = result.locale
    for (const label of labels) label.textContent = messages[label.dataset.i18n] ?? ''
    for (const { input } of searches) {
      input.placeholder = messages['panel.stage.searchStages'] ?? ''
      input.setAttribute('aria-label', input.placeholder)
    }
    renderStage()
  }

  function applyState({ locked, busy, fieldErrors = {} }) {
    // The SDK applies the theme tokens before delivering state.
    controls.disabled = locked || busy
    for (const { key, input, error } of fields) {
      error.textContent = fieldErrors[key] ?? ''
      input.setAttribute('aria-invalid', String(!!error.textContent))
    }
    renderStage()
  }

  function applyConfig({ config: { Stage } }) {
    for (const { field, input } of fields) {
      if (input.type === 'checkbox') input.checked = Stage[field]
      else input.value = Stage[field] ?? ''
    }
    status.textContent = ''
    renderStage()
  }

  const context = await panel.getContext()
  applyConfig(context)
  applyState(context)
  status.dataset.error = ''
  panel.onStateChange(state => {
    applyState(state)
    void refreshTranslations(state).catch(error => {
      status.textContent = error.message
    })
  })
  panel.onConfigReloaded(applyConfig)

  controls.addEventListener('input', async ({ target }) => {
    renderStage()
    const entry = fields.find(({ input }) => input === target)
    if (controls.disabled || !entry) return

    let value = target.value
    if (target.type === 'checkbox') value = target.checked
    if (target.type === 'number' && !target.validity.badInput) {
      value = target.value === '' ? null : target.valueAsNumber
    }
    const change = { group: 'Stage', field: entry.field, value }
    status.textContent = ''
    try {
      const result = await panel.saveConfig([change], 'draft')
      if (!result.ok) status.textContent = result.message
    } catch (error) {
      status.textContent = error.message
    }
  })

  await refreshTranslations(context)
}

mountStage().catch(error => {
  document.getElementById('controls').disabled = true
  const status = document.getElementById('status')
  status.dataset.error = ''
  status.textContent = error.message
})
