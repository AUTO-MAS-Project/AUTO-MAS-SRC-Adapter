var __AUTO_MAS_PLUGIN_MODULE__ = (function () {
  const { vue, blocks } = globalThis.__AUTO_MAS_HOST__
  const blockProps = blocks?.BasicInfoBlock?.props
  // heading 属性与 tooltip、grid 同批加入，可用来识别宿主基本信息块版本。
  const supportsBasicInfo = Array.isArray(blockProps)
    ? blockProps.includes('heading')
    : Object.hasOwn(blockProps ?? {}, 'heading')
  if (!blocks?.DeclarativeGroup) return null

  const { computed, defineComponent, h } = vue
  const sourceFields = new Set(['Base', 'IfQuickConfig'])
  const scriptHooks = new Set([
    'IfScriptBeforeTask',
    'ScriptBeforeTask',
    'IfScriptAfterTask',
    'ScriptAfterTask',
  ])

  return defineComponent({
    name: 'SrcBasicInfoPanel',
    props: { panel: { type: Object, required: true } },
    setup({ panel }) {
      const infoPanel = {
        ...panel,
        // 配置来源和旧版声明式表单由宿主保存按钮统一提交。
        saveConfig: changes => panel.saveConfig(changes, 'draft'),
        groups: computed(() =>
          panel.groups.value
            .filter(group => group.name === 'Info')
            .map(group => ({
              ...group,
              // 宿主在通知前独立渲染脚本钩子，旧版声明式表单无需重复展示。
              hints: group.hints.filter(hint =>
                supportsBasicInfo ? sourceFields.has(hint.field) : !scriptHooks.has(hint.field)
              ),
            }))
        ),
      }
      const renderInfo = () => h(blocks.DeclarativeGroup, { panel: infoPanel, groups: ['Info'] })
      if (!supportsBasicInfo) return renderInfo
      const extraFields = computed(() => [
        {
          field: 'Id',
          grid: { md: 12 },
          tooltip: [
            panel.t('panel.basicInfo.accountSwitch'),
            panel.t('panel.basicInfo.cnPhone'),
            panel.t('panel.basicInfo.bilibiliAccount'),
          ],
        },
        { field: 'Password', grid: { md: 12 }, hint: panel.t('panel.basicInfo.passwordTip') },
        { field: 'Server', grid: { md: 12, startRow: true } },
      ])

      return () =>
        h(
          blocks.BasicInfoBlock,
          { panel, extraFields: extraFields.value },
          {
            default: () => h('div', { class: 'src-basic-info-source' }, [renderInfo()]),
          }
        )
    },
  })
})()
