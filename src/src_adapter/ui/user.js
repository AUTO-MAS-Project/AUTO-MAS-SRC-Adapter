var __AUTO_MAS_PLUGIN_MODULE__ = (function () {
  // 保留原关卡组件的交互实现，账号整页只负责组合公开宿主区块。
  const StagePanel = (function () {
    const { vue, antd, ui, controls } = globalThis.__AUTO_MAS_HOST__
    const { defineComponent, h, ref, reactive, computed, watch } = vue

    const STAGE_OPTIONS = {
      channel: ['Relic', 'Materials', 'Ornament'],
      relic: [
        '-',
        'Cavern_of_Corrosion_Path_of_the_Secret_Actor',
        'Cavern_of_Corrosion_Path_of_Insight',
        'Cavern_of_Corrosion_Path_of_Possession',
        'Cavern_of_Corrosion_Path_of_Hidden_Salvation',
        'Cavern_of_Corrosion_Path_of_Thundersurge',
        'Cavern_of_Corrosion_Path_of_Aria',
        'Cavern_of_Corrosion_Path_of_Uncertainty',
        'Cavern_of_Corrosion_Path_of_Cavalier',
        'Cavern_of_Corrosion_Path_of_Dreamdive',
        'Cavern_of_Corrosion_Path_of_Darkness',
        'Cavern_of_Corrosion_Path_of_Elixir_Seekers',
        'Cavern_of_Corrosion_Path_of_Conflagration',
        'Cavern_of_Corrosion_Path_of_Holy_Hymn',
        'Cavern_of_Corrosion_Path_of_Providence',
        'Cavern_of_Corrosion_Path_of_Drifting',
        'Cavern_of_Corrosion_Path_of_Jabbing_Punch',
        'Cavern_of_Corrosion_Path_of_Gelid_Wind',
      ],
      ornament: [
        '-',
        'Divergent_Universe_Bugs_Incoming',
        'Divergent_Universe_Gilded_Recollection',
        'Divergent_Universe_Within_the_West_Wind',
        'Divergent_Universe_Moonlit_Blood',
        'Divergent_Universe_Unceasing_Strife',
        'Divergent_Universe_Famished_Worker',
        'Divergent_Universe_Eternal_Comedy',
        'Divergent_Universe_To_Sweet_Dreams',
        'Divergent_Universe_Pouring_Blades',
        'Divergent_Universe_Fruit_of_Evil',
        'Divergent_Universe_Permafrost',
        'Divergent_Universe_Gentle_Words',
        'Divergent_Universe_Smelted_Heart',
        'Divergent_Universe_Untoppled_Walls',
      ],
      materials: [
        '-',
        'Calyx_Golden_Memories_Planarcadia',
        'Calyx_Golden_Aether_Planarcadia',
        'Calyx_Golden_Treasures_Planarcadia',
        'Calyx_Golden_Memories_Amphoreus',
        'Calyx_Golden_Aether_Amphoreus',
        'Calyx_Golden_Treasures_Amphoreus',
        'Calyx_Golden_Memories_Penacony',
        'Calyx_Golden_Aether_Penacony',
        'Calyx_Golden_Treasures_Penacony',
        'Calyx_Golden_Memories_The_Xianzhou_Luofu',
        'Calyx_Golden_Aether_The_Xianzhou_Luofu',
        'Calyx_Golden_Treasures_The_Xianzhou_Luofu',
        'Calyx_Golden_Memories_Jarilo_VI',
        'Calyx_Golden_Aether_Jarilo_VI',
        'Calyx_Golden_Treasures_Jarilo_VI',
        'Calyx_Crimson_Destruction_Herta_StorageZone',
        'Calyx_Crimson_Destruction_Luofu_ScalegorgeWaterscape',
        'Calyx_Crimson_Destruction_Planarcadia_InkfordHermitage',
        'Calyx_Crimson_Preservation_Herta_SupplyZone',
        'Calyx_Crimson_Preservation_Penacony_ClockStudiosThemePark',
        'Calyx_Crimson_The_Hunt_Jarilo_OutlyingSnowPlains',
        'Calyx_Crimson_The_Hunt_Penacony_SoulGladScorchsandAuditionVenue',
        'Calyx_Crimson_The_Hunt_Amphoreus_MemortisShoreRuinsofTime',
        'Calyx_Crimson_Abundance_Jarilo_BackwaterPass',
        'Calyx_Crimson_Abundance_Luofu_FyxestrollGarden',
        'Calyx_Crimson_Erudition_Jarilo_RivetTown',
        'Calyx_Crimson_Erudition_Penacony_PenaconyGrandTheater',
        'Calyx_Crimson_Erudition_Planarcadia_SeafeldTVTower',
        'Calyx_Crimson_Harmony_Jarilo_RobotSettlement',
        'Calyx_Crimson_Harmony_Penacony_TheReverieDreamscape',
        'Calyx_Crimson_Nihility_Jarilo_GreatMine',
        'Calyx_Crimson_Nihility_Luofu_AlchemyCommission',
        'Calyx_Crimson_Nihility_Amphoreus_RadiantScarwoodGroveofEpiphany',
        'Calyx_Crimson_Remembrance_Amphoreus_StrifeRuinsCastrumKremnos',
        'Calyx_Crimson_Elation_Planarcadia_WorldEndTavern',
        'Stagnant_Shadow_Spike',
        'Stagnant_Shadow_Perdition',
        'Stagnant_Shadow_Duty',
        'Stagnant_Shadow_Deepsheaf',
        'Stagnant_Shadow_Blaze',
        'Stagnant_Shadow_Scorch',
        'Stagnant_Shadow_Roast',
        'Stagnant_Shadow_Ire',
        'Stagnant_Shadow_Ashes',
        'Stagnant_Shadow_Rime',
        'Stagnant_Shadow_Icicle',
        'Stagnant_Shadow_Nectar',
        'Stagnant_Shadow_Sirens',
        'Stagnant_Shadow_Fulmination',
        'Stagnant_Shadow_Doom',
        'Stagnant_Shadow_Mechwolf',
        'Stagnant_Shadow_Soundburst',
        'Stagnant_Shadow_Gust',
        'Stagnant_Shadow_Celestial',
        'Stagnant_Shadow_Gloam',
        'Stagnant_Shadow_Cinders',
        'Stagnant_Shadow_Quanta',
        'Stagnant_Shadow_Abomination',
        'Stagnant_Shadow_Gelidmoon',
        'Stagnant_Shadow_Devour',
        'Stagnant_Shadow_Mirage',
        'Stagnant_Shadow_Puppetry',
        'Stagnant_Shadow_Timbre',
        'Stagnant_Shadow_Sloggyre',
      ],
      echo_of_war: [
        '-',
        'Echo_of_War_The_Comedy_of_Doom',
        'Echo_of_War_Rusted_Crypt_of_the_Iron_Carcass',
        'Echo_of_War_Glance_of_Twilight',
        'Echo_of_War_Inner_Beast_Battlefield',
        'Echo_of_War_Salutations_of_Ashen_Dreams',
        'Echo_of_War_Borehole_Planet_Past_Nightmares',
        'Echo_of_War_Divine_Seed',
        'Echo_of_War_End_of_the_Eternal_Freeze',
        'Echo_of_War_Destruction_Beginning',
      ],
      simulated_universe_world: [
        '-',
        'Simulated_Universe_World_3',
        'Simulated_Universe_World_4',
        'Simulated_Universe_World_5',
        'Simulated_Universe_World_6',
        'Simulated_Universe_World_8',
      ],
    }

    function stageKind(value) {
      if (!value || value === '-') return ''
      return String(value).split('_').slice(0, 2).join('_')
    }

    function filterStageOption(input, option) {
      const query = String(input || '')
        .trim()
        .toLowerCase()
      if (!query) return true
      const label = String(option?.label || '').toLowerCase()
      const value = String(option?.value || '').toLowerCase()
      return value === '-' || label.includes(query) || value.includes(query)
    }

    return defineComponent({
      name: 'SrcAscensionMaterials',
      props: {
        panel: { type: Object, required: true },
      },
      setup(props) {
        const panel = props.panel
        const materialCategory = ref('')
        const statusMsg = ref('')

        const draft = reactive({
          channel: 'Relic',
          relic: '-',
          ornament: '-',
          materials: '-',
          echo_of_war: '-',
          simulated_universe_world: '-',
          extract_reserved_trailblaze_power: false,
          use_fuel: false,
          fuel_reserve: 0,
        })

        const disabled = computed(() => panel.locked.value || panel.busy.value)
        const stageValues = computed(() => panel.values.value.stage || {})
        const fieldErrors = computed(() => panel.fieldErrors.value || {})

        function syncDraft() {
          const s = stageValues.value
          draft.channel = s.channel ?? 'Relic'
          draft.relic = s.relic ?? '-'
          draft.ornament = s.ornament ?? '-'
          draft.materials = s.materials ?? '-'
          draft.echo_of_war = s.echo_of_war ?? '-'
          draft.simulated_universe_world = s.simulated_universe_world ?? '-'
          draft.extract_reserved_trailblaze_power = Boolean(s.extract_reserved_trailblaze_power)
          draft.use_fuel = Boolean(s.use_fuel)
          draft.fuel_reserve = s.fuel_reserve ?? 0
          statusMsg.value = ''
        }

        watch([stageValues, () => panel.configRevision.value], syncDraft, {
          immediate: true,
          deep: true,
        })

        function fieldOptions(field) {
          const group = panel.groups.value.find(item => item.name === 'stage')
          const hint = group?.hints.find(item => item.field === field)
          const values =
            hint && Array.isArray(hint.options) && hint.options.length > 0
              ? hint.options.map(opt => opt.value)
              : STAGE_OPTIONS[field]
          return values.map(value => ({
            value,
            label: panel.t(`stage.${field}.options.${value}`),
          }))
        }

        async function commitStage(field, value) {
          if (disabled.value) return
          statusMsg.value = ''
          try {
            const result = await panel.saveConfig([{ group: 'stage', field, value }], 'commit')
            if (!result.ok) statusMsg.value = result.message
          } catch (error) {
            statusMsg.value = error.message
          }
        }

        function renderSelectCol(field, options, searchable) {
          const errorText = fieldErrors.value[`stage.${field}`] || ''
          return h(
            antd.Col,
            { xs: 24, md: 12 },
            {
              default: () =>
                h(
                  antd.FormItem,
                  {
                    label: panel.t(`stage.${field}.label`),
                    validateStatus: errorText ? 'error' : undefined,
                    help: errorText || undefined,
                  },
                  {
                    default: () =>
                      h(antd.Select, {
                        size: 'large',
                        listHeight: controls.DEFAULT_DROPDOWN_LIST_HEIGHT,
                        getPopupContainer: controls.resolvePluginPopupContainer,
                        showSearch: searchable,
                        filterOption: searchable ? filterStageOption : undefined,
                        placeholder: searchable ? panel.t('panel.stage.searchStages') : undefined,
                        value: draft[field],
                        disabled: disabled.value,
                        options,
                        onChange: value => {
                          draft[field] = value
                          void commitStage(field, value)
                        },
                      }),
                  }
                ),
            }
          )
        }

        return () => {
          if (panel.values.value.info?.if_quick_config === false) return null

          const t = panel.t
          const activeField = draft.channel.toLowerCase()
          const activeValue = draft[activeField] ?? '-'
          const activeText =
            activeValue && activeValue !== '-'
              ? t(`stage.${activeField}.options.${activeValue}`)
              : t('panel.stage.disabled')
          const kind = stageKind(activeValue)

          const categoryOptions = [
            { value: '', label: t('panel.stage.all') },
            { value: 'Calyx_Golden', label: t('panel.stage.calyxGolden') },
            { value: 'Calyx_Crimson', label: t('panel.stage.calyxCrimson') },
            { value: 'Stagnant_Shadow', label: t('panel.stage.stagnantShadow') },
          ]

          const materialOptions = fieldOptions('materials').filter(option => {
            if (!materialCategory.value) return true
            return (
              option.value === '-' ||
              option.value === draft.materials ||
              option.value.startsWith(materialCategory.value)
            )
          })

          const showFuelReserve = draft.use_fuel || Boolean(fieldErrors.value['stage.fuel_reserve'])
          const extractErr = fieldErrors.value['stage.extract_reserved_trailblaze_power'] || ''
          const fuelErr = fieldErrors.value['stage.use_fuel'] || ''
          const reserveErr = fieldErrors.value['stage.fuel_reserve'] || ''

          return h('div', { class: 'src-stage-panel' }, [
            h(
              ui.SectionCard,
              { variant: 'plain', title: t('panel.stage.stageConfiguration') },
              {
                default: () => [
                  statusMsg.value
                    ? h(antd.Alert, {
                        type: 'error',
                        showIcon: true,
                        message: statusMsg.value,
                        class: 'src-stage-alert',
                      })
                    : null,
                  h(
                    antd.Form,
                    { layout: 'vertical', disabled: disabled.value },
                    {
                      default: () => [
                        h(
                          antd.Row,
                          { gutter: 24 },
                          {
                            default: () => [
                              renderSelectCol('channel', fieldOptions('channel'), false),
                              h(
                                antd.Col,
                                { xs: 24, md: 12 },
                                {
                                  default: () =>
                                    h(
                                      antd.FormItem,
                                      { label: t('panel.stage.activeStage') },
                                      {
                                        default: () =>
                                          h('div', { class: 'src-stage-active-wrap' }, [
                                            h(
                                              'span',
                                              { class: 'src-stage-badge', 'data-kind': kind },
                                              activeText
                                            ),
                                          ]),
                                      }
                                    ),
                                }
                              ),
                              renderSelectCol('relic', fieldOptions('relic'), true),
                              renderSelectCol('ornament', fieldOptions('ornament'), true),
                              h(
                                antd.Col,
                                { xs: 24, md: 12 },
                                {
                                  default: () =>
                                    h(
                                      antd.FormItem,
                                      { label: t('panel.stage.materialCategory') },
                                      {
                                        default: () =>
                                          h(antd.Select, {
                                            size: 'large',
                                            listHeight: controls.DEFAULT_DROPDOWN_LIST_HEIGHT,
                                            getPopupContainer: controls.resolvePluginPopupContainer,
                                            value: materialCategory.value,
                                            disabled: disabled.value,
                                            options: categoryOptions,
                                            onChange: value => {
                                              materialCategory.value = value
                                            },
                                          }),
                                      }
                                    ),
                                }
                              ),
                              renderSelectCol('materials', materialOptions, true),
                              renderSelectCol('echo_of_war', fieldOptions('echo_of_war'), true),
                              renderSelectCol(
                                'simulated_universe_world',
                                fieldOptions('simulated_universe_world'),
                                true
                              ),
                              h(
                                antd.Col,
                                { xs: 24, md: 12 },
                                {
                                  default: () =>
                                    h(
                                      antd.FormItem,
                                      {
                                        validateStatus: extractErr ? 'error' : undefined,
                                        help: extractErr || undefined,
                                      },
                                      {
                                        default: () =>
                                          h(ui.SwitchTile, {
                                            title: t('stage.extract_reserved_trailblaze_power.label'),
                                            checked: draft.extract_reserved_trailblaze_power,
                                            disabled: disabled.value,
                                            onChange: checked => {
                                              draft.extract_reserved_trailblaze_power = checked
                                              void commitStage(
                                                'extract_reserved_trailblaze_power',
                                                checked
                                              )
                                            },
                                          }),
                                      }
                                    ),
                                }
                              ),
                              h(
                                antd.Col,
                                { xs: 24, md: 12 },
                                {
                                  default: () =>
                                    h(
                                      antd.FormItem,
                                      {
                                        validateStatus: fuelErr ? 'error' : undefined,
                                        help: fuelErr || undefined,
                                      },
                                      {
                                        default: () =>
                                          h(ui.SwitchTile, {
                                            title: t('stage.use_fuel.label'),
                                            checked: draft.use_fuel,
                                            disabled: disabled.value,
                                            onChange: checked => {
                                              draft.use_fuel = checked
                                              void commitStage('use_fuel', checked)
                                            },
                                          }),
                                      }
                                    ),
                                }
                              ),
                              showFuelReserve
                                ? h(
                                    antd.Col,
                                    { xs: 24, md: 12 },
                                    {
                                      default: () =>
                                        h(
                                          antd.FormItem,
                                          {
                                            label: t('stage.fuel_reserve.label'),
                                            extra: t('stage.fuel_reserve.tip'),
                                            validateStatus: reserveErr ? 'error' : undefined,
                                            help: reserveErr || undefined,
                                          },
                                          {
                                            default: () =>
                                              h(antd.InputNumber, {
                                                size: 'large',
                                                class: 'src-full-width',
                                                min: 0,
                                                max: 9999,
                                                value: draft.fuel_reserve,
                                                disabled: disabled.value,
                                                'onUpdate:value': value => {
                                                  draft.fuel_reserve = value
                                                },
                                                onBlur: () => {
                                                  const value = draft.fuel_reserve
                                                  const normalized =
                                                    value === '' || value === undefined
                                                      ? null
                                                      : value
                                                  void commitStage('fuel_reserve', normalized)
                                                },
                                              }),
                                          }
                                        ),
                                    }
                                  )
                                : null,
                            ],
                          }
                        ),
                      ],
                    }
                  ),
                ],
              }
            ),
          ])
        }
      },
    })
  })()

  const { vue, blocks } = globalThis.__AUTO_MAS_HOST__
  const { computed, defineComponent, h } = vue
  const scriptHooks = new Set([
    'if_script_before_task',
    'script_before_task',
    'if_script_after_task',
    'script_after_task',
  ])
  return defineComponent({
    name: 'SrcUserPage',
    props: { panel: { type: Object, required: true } },
    setup({ panel }) {
      const infoPanel = {
        ...panel,
        groups: computed(() =>
          panel.groups.value.map(group =>
            group.name === 'info'
              ? { ...group, hints: group.hints.filter(hint => !scriptHooks.has(hint.field)) }
              : group
          )
        ),
      }
      return () =>
        h('div', { class: 'src-user-page' }, [
          h(blocks.DeclarativeGroup, { panel: infoPanel, groups: ['info'] }),
          h(StagePanel, { panel }),
          h(blocks.ScriptHooksBlock, { panel }),
          h(blocks.NotifyBlock, { panel }),
          h(blocks.WebhooksBlock, { panel }),
        ])
    },
  })
})()
