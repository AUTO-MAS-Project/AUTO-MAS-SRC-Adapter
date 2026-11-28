async function mountEditor(updatePage = () => {}) {
  const form = document.querySelector('form')
  const controls = document.getElementById('controls')
  const status = document.getElementById('status')
  const save = document.getElementById('save')
  const fields = new Map([...form.querySelectorAll('[data-field]')].map(row => {
    const key = row.dataset.field
    const [group, field] = key.split('.')
    const inputs = [...row.querySelectorAll('input, select, textarea')]
    return [key, { group, field, inputs, input: inputs[0], row, error: row.querySelector('.field-error') }]
  }))
  const dependencies = [...form.querySelectorAll('[data-depends]')]
  let localeIndex = -1
  let state = { locked: true }
  let saving = false
  let picking = false
  let ready = false
  let feedback = ''
  let detail = ''
  let revision = 0
  const t = key => panelMessages[key][localeIndex]
  function setLocale(locale) {
    const index = panelLocales.indexOf(locale)
    const next = index < 0 ? panelLocales.indexOf('en-US') : index
    if (next === localeIndex) return
    localeIndex = next
    document.documentElement.lang = panelLocales[next]
    for (const el of document.querySelectorAll('[data-i18n]')) {
      el.textContent = t(el.dataset.i18n)
    }
  }

  function value({ input, inputs, row, dateSuffix }) {
    if (input.type === 'radio') return inputs.find(item => item.checked)?.value
    if (input.type === 'checkbox') return input.checked
    if (input.type === 'number') return Number.isNaN(input.valueAsNumber) ? null : input.valueAsNumber
    if (input.type === 'date') return input.value ? input.value + dateSuffix : null
    if (row.querySelector('[data-pick]')) return input.value || null
    return input.value
  }

  function write(field, next) {
    const { input, inputs } = field
    if (input.type === 'radio') {
      for (const option of inputs) option.checked = option.value === next
    } else if (input.type === 'checkbox') input.checked = next
    else if (input.type === 'date') {
      // Editing the calendar day preserves the stored time and offset.
      field.dateSuffix = next?.slice(10) ?? ''
      input.value = next?.slice(0, 10) ?? ''
    } else input.value = next ?? ''
  }

  const dirty = field => value(field) !== field.baseline
  const change = field => ({ group: field.group, field: field.field, value: value(field) })
  function validation(field) {
    const { input } = field
    if (input.validity.valid) return ''
    if (input.type === 'number' && !input.validity.valueMissing) {
      return t('integerRange').replace('{min}', input.min).replace('{max}', input.max)
    }
    return t(input.validity.typeMismatch ? 'invalidEmail' : 'required')
  }

  function render() {
    controls.disabled = !ready || state.locked || state.busy || saving
    const edited = [...fields.values()].some(dirty)
    save.disabled = controls.disabled || picking || !edited
    for (const row of dependencies) {
      const enabled = row.dataset.depends.split(' ').every(key => fields.get(key).input.checked)
      if (row.tagName === 'SECTION') row.hidden = !enabled
      else {
        for (const el of row.querySelectorAll('input, select, textarea')) el.disabled = !enabled
      }
    }
    for (const field of fields.values()) {
      const button = field.row.querySelector('[data-pick]')
      if (button) button.disabled = picking || field.input.disabled
      const message = field.hostError || (field.touched && validation(field)) || ''
      field.error.textContent = message
      for (const el of field.inputs) el.setAttribute('aria-invalid', String(Boolean(message)))
    }
    const message = feedback || (state.locked ? 'core.plugins.readOnly'
      : edited ? 'youHaveUnsavedChanges' : 'core.plugins.saved')
    status.textContent = [t(message), detail].filter(Boolean).join(' ')
    updatePage()
  }

  function applyConfig(config, keepEdits = false) {
    for (const field of fields.values()) {
      const next = config[field.group]?.[field.field]
      if (next === undefined) {
        ready = false
        feedback = 'missingField'
        detail = field.group + '.' + field.field
        render()
        return
      }
      if (keepEdits && field.baseline !== undefined && dirty(field)) continue
      write(field, next)
      field.baseline = field.lastValid = value(field)
      field.touched = false
      field.hostError = ''
    }
    if (feedback === 'missingField') feedback = detail = ''
    ready = true
    render()
  }

  function failed(result) {
    feedback = 'core.plugins.saveFailed'
    detail = result.message
    for (const [key, message] of Object.entries(result.fieldErrors ?? {})) {
      if (fields.has(key)) fields.get(key).hostError = message
    }
  }

  setLocale('zh-CN')
  feedback = 'loadingConfiguration'
  render()
  const panel = globalThis.connectPanel()
  const context = await panel.readConfig()
  state = context
  setLocale(context.locale)
  feedback = ''
  applyConfig(context.config)

  panel.onStateChange(next => {
    state = next
    setLocale(next.locale)
    render()
  })
  panel.onConfigReloaded(config => applyConfig(config, true))

  async function stage(field) {
    const version = ++revision
    const edited = [field]
    feedback = detail = field.hostError = ''
    field.touched = true
    if (!validation(field)) field.lastValid = value(field)
    // A switch can hide an unfinished numeric edit. Restore its last valid draft before disabling it.
    for (const row of dependencies) {
      if (!row.dataset.depends.split(' ').includes(field.row.dataset.field) || field.input.checked) continue
      for (const dependent of fields.values()) {
        if (!row.contains(dependent.input) || !dependent.touched || !validation(dependent)) continue
        write(dependent, dependent.lastValid)
        dependent.touched = false
        edited.push(dependent)
      }
    }
    render()
    try {
      const result = await panel.saveConfig(edited.map(change), 'draft')
      if (version === revision && !result.ok) failed(result)
    } catch (error) {
      if (version === revision) failed(error)
    }
    render()
  }

  form.addEventListener('input', event => {
    const row = event.target.closest('[data-field]')
    if (row) void stage(fields.get(row.dataset.field))
    else updatePage()
  })
  form.addEventListener('click', async event => {
    const button = event.target.closest('[data-pick]')
    if (!button || controls.disabled || button.disabled) return
    const field = fields.get(button.closest('[data-field]').dataset.field)
    picking = true
    feedback = detail = ''
    render()
    try {
      const result = await panel.pickPath({ mode: button.dataset.pick, title: button.textContent })
      if (result.code === 'unavailable') feedback = 'manualPath'
      else if (result.path && !controls.disabled && !field.input.disabled) {
        write(field, result.path)
        await stage(field)
      }
    } catch (error) {
      feedback = 'manualPath'
      detail = error.message
    } finally {
      picking = false
      render()
    }
  })

  form.addEventListener('submit', async event => {
    event.preventDefault()
    if (save.disabled) return
    const edited = [...fields.values()].filter(dirty)
    const invalid = edited.find(field => validation(field))
    if (invalid) {
      invalid.touched = true
      feedback = 'invalid'
      detail = ''
      render()
      invalid.input.focus()
      return
    }
    ++revision
    saving = true
    feedback = 'savingNow'
    detail = ''
    render()
    let committed = false
    try {
      const result = await panel.saveConfig(edited.map(change), 'commit')
      if (!result.ok) {
        failed(result)
        return
      }
      committed = true
      for (const field of edited) {
        field.baseline = value(field)
        field.hostError = ''
      }
      const { config } = await panel.readConfig()
      feedback = ''
      applyConfig(config)
    } catch (error) {
      feedback = committed ? 'reloadFailed' : 'core.plugins.saveFailed'
      detail = error.message
    } finally {
      saving = false
      render()
    }
  })
}

function showPanelError(error) {
  document.getElementById('controls').disabled = true
  document.getElementById('save').disabled = true
  document.getElementById('status').textContent = error.message
}
