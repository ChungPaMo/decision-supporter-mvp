// Edge timing regression for the result checker, independent of business APIs.
import assert from 'node:assert/strict';
import { chromium } from '../../frontend/node_modules/playwright/index.mjs';
import { askResult } from './help-result-check.mjs';

const browser = await chromium.launch({ channel: 'msedge' });
try {
  const page = await browser.newPage();
  const question = '어떤 자재가 얼마나 부족해?';
  const answer = 'MC-CORE 342646 EA\n다음 확인';
  for (const mode of ['missing', 'pending', 'wrong-question', 'delayed']) {
    await page.setContent('<style>.helpReply {white-space:pre-line}</style><dialog open aria-label="AI 도우미"><textarea></textarea><button>전송</button></dialog>');
    await page.evaluate(({ mode, question, answer }) => {
      const panel = document.querySelector('dialog');
      function add(prompt, body) {
        const row = document.createElement('div');
        row.innerHTML = '<p class="myQuestion"></p><div class="helpReply"><p></p></div>';
        row.firstChild.textContent = prompt;
        row.lastChild.firstChild.textContent = body;
        panel.append(row);
        return row.lastChild.firstChild;
      }
      for (let i=0; i<32; i++) add(question, answer);
      panel.querySelector('button').onclick = () => {
        if (mode === 'missing') return;
        panel.querySelector('.myQuestion').parentElement.remove();
        const target = add(mode === 'wrong-question' ? '다른 질문' : question, '답변 작성 중…');
        if (mode !== 'pending') setTimeout(() => { target.textContent = answer; }, 140);
      };
    }, { mode, question, answer });
    if (mode === 'delayed') assert.equal(await askResult(page, question, 3000), answer);
    else await assert.rejects(askResult(page, question, 650), { name: 'TimeoutError' });
    console.log(mode, 'passed');
  }
} finally { await browser.close(); }
