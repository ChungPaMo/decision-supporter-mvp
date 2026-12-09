import assert from 'node:assert/strict';
import path from 'node:path';

const currentResult = '현재 결과를 설명해 주세요';

// React keys each turn by message ID. At capacity it removes the oldest DOM
// node, so both the count and the set of nodes before submission matter.
export async function askResult(page, question, timeout = 30000) {
  const panel = page.getByRole('dialog', { name: 'AI 도우미', exact: true });
  const before = await panel.evaluateHandle(el => Array.from(el.querySelectorAll('.helpReply')));
  try {
    if (question === currentResult) {
      await panel.getByRole('button', { name: question, exact: true }).click();
    } else {
      await panel.getByRole('textbox').fill(question);
      await panel.getByRole('button', { name: '전송', exact: true }).click();
    }
    const completed = await page.waitForFunction(({ before, question }) => {
      const replies = document.querySelectorAll('dialog[open][aria-label="AI 도우미"] .helpReply');
      const latest = replies[replies.length - 1];
      if (replies.length < before.length || !latest || before.includes(latest)) return false;
      const prompt = latest.previousElementSibling;
      if (!prompt?.matches('.myQuestion') || prompt.innerText !== question) return false;
      const body = latest.querySelector(':scope > p')?.innerText;
      return body && !body.includes('답변 작성 중') && body.includes('다음 확인') ? body : false;
    }, { before, question }, { timeout });
    try { return await completed.jsonValue(); } finally { await completed.dispose(); }
  } finally { await before.dispose(); }
}

export async function checkHelp(page, name, expected) {
  if (!process.env.UPLOAD_E2E_HELP) return;
  await page.getByRole('button', { name: 'AI 도우미', exact: true }).click();
  const questions = name === 'child' ? [currentResult, '왜 실행 불가야?', '어떤 자재가 얼마나 부족해?'] : [currentResult];
  for (const question of questions) {
    const text = await askResult(page, question);
    for (const value of expected) assert.ok(text.includes(String(value)), name+' '+question+' missing '+value+' in '+text);
    console.log('HELP VERIFIED', name, question, text);
  }
  await page.screenshot({path:path.join(process.env.UPLOAD_E2E_SCREENSHOTS,'help-'+name+'.png')});
  await page.getByRole('dialog').getByRole('button',{name:'최소화'}).click();
}
