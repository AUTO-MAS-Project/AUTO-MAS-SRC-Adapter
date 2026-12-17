// 将本文件复制到配套宿主 frontend/e2e/，按 docs/testing/e2e.md 准备插件，
// 设置 AUTO_MAS_E2E_PLUGIN_PROJECTS 指向本仓库，在 frontend 执行 yarn e2e src-checkpoint.pw.ts。
import { expect, test } from './fixtures'

test('SRC 账号与关卡共用宿主草稿，Ctrl+S 结算仍在输入的燃料数', async ({ app, page }) => {
  test.skip(
    process.env.AUTO_MAS_E2E_REAL === '1' || process.env.AUTO_MAS_E2E_IN_PLACE === '1',
    '只在隔离数据根中创建测试托管和账号'
  )
  const backend = `http://127.0.0.1:${process.env.AUTO_MAS_E2E_BACKEND_PORT ?? 36174}`
  const post = async (path: string, data: unknown) => {
    const response = await page.request.post(`${backend}/api/scripts/${path}`, { data })
    const body = await response.json()
    expect(body.code, body.message).toBe(200)
    return body
  }
  const { scriptId } = await post('add', { type: 'SRC' })
  try {
    const { userId } = await post('user/add', { scriptId })
    const target = { scriptId, userId }
    await post('user/update', {
      ...target,
      data: { info: { if_quick_config: true, name: 'SRC A' } },
    })
    const read = async () => (await post('user/get', target)).data[userId]
    const writes: Record<string, unknown>[] = []
    page.on('request', request => {
      if (request.url().endsWith('/api/scripts/user/update'))
        writes.push(request.postDataJSON().data)
    })

    await app.goto(`/scripts/${scriptId}/users/${userId}/edit/plugin/SRC`)
    const stage = page.locator('.src-stage-panel')
    const name = page.locator('.src-user-page .account-info-preset').getByRole('textbox').first()
    const reserve = stage.getByRole('spinbutton')
    const saved = page.locator('.save-status .saved')
    await expect(name).toHaveValue('SRC A')
    await name.fill('SRC B')
    await stage.getByRole('switch', { name: 'Use fuel', exact: true }).click()
    await reserve.fill('37')
    await expect(reserve).toBeFocused()
    await expect(page.locator('.save-status .pending')).toBeVisible()
    expect(writes).toHaveLength(0)
    await page.keyboard.press('Control+s')
    await expect(saved).toBeVisible()
    expect(writes).toEqual([
      { info: { name: 'SRC B' }, stage: { use_fuel: true, fuel_reserve: 37 } },
    ])
    expect(await read()).toMatchObject(writes[0])

    // 保留燃料必须是整数。拒绝时账号名也不能单独生效。
    await name.fill('SRC C')
    await reserve.fill('1.5')
    await page.keyboard.press('Control+s')
    await expect(page.locator('.save-status .failed')).toBeVisible()
    await expect(name).toHaveValue('SRC C')
    await expect(reserve).toHaveValue('1.5')
    expect(await read()).toMatchObject(writes[0])
    await reserve.fill('58')
    await page.locator('.save-status .pending').click()
    await expect(saved).toBeVisible()
    expect(writes).toHaveLength(3)
    expect(writes[2]).toEqual({ info: { name: 'SRC C' }, stage: { fuel_reserve: 58 } })
    expect(await read()).toMatchObject(writes[2])

    // 超限时 InputNumber 直到失焦才发出修正值，不能保存上一次的数字。
    await reserve.fill('10012')
    await page.keyboard.press('Control+s')
    await expect.poll(async () => (await read()).stage.fuel_reserve).toBe(9999)
    await expect(reserve).toHaveValue('9999')
    expect(writes).toHaveLength(4)
  } finally {
    await app.goto('/scripts')
    await post('delete', { scriptId })
  }
})
