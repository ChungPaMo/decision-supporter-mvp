import assert from 'node:assert/strict';
import path from 'node:path';
export async function checkHelp(page, name, expected) {
  if (!process.env.UPLOAD_E2E_HELP) return;
  await page.getByRole('button',{name:'AI 도우미',exact:true}).click();
  const panel=page.getByRole('dialog');
  await panel.getByRole('button',{name:'현재 결과를 설명해 주세요'}).click();
  const reply=panel.locator('.helpReply').last();
  await reply.getByText(/다음 확인/).waitFor();
  const text=await reply.innerText();
  for(const value of expected) assert.ok(text.includes(String(value)), name+' missing '+value+' in '+text);
  if (name==='child') {
    for (const question of ['왜 실행 불가야?', '어떤 자재가 얼마나 부족해?']) {
      await panel.getByRole('textbox').fill(question);
      await panel.getByRole('button',{name:'전송',exact:true}).click();
      const next=panel.locator('.helpReply').last();
      await next.getByText(/다음 확인/).waitFor();
      const explanation=await next.innerText();
      for(const value of expected) assert.ok(explanation.includes(String(value)), question+' '+value);
    }
  }
  console.log('HELP VERIFIED',name,text);
  await page.screenshot({path:path.join(process.env.UPLOAD_E2E_SCREENSHOTS,'help-'+name+'.png')});
  await panel.getByRole('button',{name:'최소화'}).click();
}
