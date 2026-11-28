const category = document.getElementById('material-category')
const materials = document.getElementById('Stage-Materials')
const channel = document.getElementById('Stage-Channel')
const activeStage = document.getElementById('active-stage')

function updateStages() {
  for (const option of materials.options) {
    option.hidden = option.value !== '-' && !option.selected && !option.value.startsWith(category.value)
  }
  const selected = document.getElementById('Stage-' + channel.value)
  activeStage.textContent = selected.selectedOptions[0]?.textContent ?? ''
}

mountEditor(updateStages).catch(showPanelError)
