import test from 'node:test'
import assert from 'node:assert/strict'
import { insertLink, markdownBlocks, structure, toggleLines, toggleWrap } from '../src/components/richText.js'

test('bold and italic wrap the selection and toggle back', () => {
  assert.deepEqual(toggleWrap('hello world', { start: 6, end: 11 }, '**'), { value: 'hello **world**', start: 8, end: 13 })
  assert.deepEqual(toggleWrap('hello **world**', { start: 8, end: 13 }, '**'), { value: 'hello world', start: 6, end: 11 })
  assert.equal(toggleWrap('a word ', { start: 2, end: 7 }, '*').value, 'a *word* ', 'trailing space stays outside the marks')
})

test('headings and lists apply to every selected line and toggle off', () => {
  assert.equal(toggleLines('Вступ\nЯк це працює', { start: 7, end: 7 }, 'h2').value, 'Вступ\n\n## Як це працює')
  assert.equal(toggleLines('a\nb\nc', { start: 0, end: 5 }, 'ol').value, '1. a\n2. b\n3. c')
  assert.equal(toggleLines('- a\n- b', { start: 0, end: 7 }, 'ul').value, 'a\nb')
})

test('link keeps the selected text as its label and selects the address', () => {
  const result = insertLink('go here', { start: 3, end: 7 }, '/catalog')
  assert.equal(result.value, 'go [here](/catalog)')
  assert.equal(result.value.slice(result.start, result.end), '/catalog')
})

test('"Структурувати" turns pasted plain text into headings, paragraphs and lists', () => {
  const pasted = 'Вступний абзац про одноразки, досить довгий.\nЯк це працює\nПід час вдиху датчик вмикає акумулятор і нагріває спіраль.\nНайпопулярніші моделі\nVozol Gear 50000\nElf Bar BC45000\nRIF Bar 40000\nЧим вони відрізняються\nОсновне – обʼєм рідини й міцність нікотину.'
  assert.equal(structure(pasted), [
    'Вступний абзац про одноразки, досить довгий.', '## Як це працює',
    'Під час вдиху датчик вмикає акумулятор і нагріває спіраль.', '## Найпопулярніші моделі',
    '- Vozol Gear 50000\n- Elf Bar BC45000\n- RIF Bar 40000', '## Чим вони відрізняються',
    'Основне – обʼєм рідини й міцність нікотину.',
  ].join('\n\n'))
  assert.equal(structure('## Готово\n\nТекст.'), '## Готово\n\nТекст.', 'marked-up text is left alone')
})

test('preview splits headings and lists even without blank lines', () => {
  assert.deepEqual(markdownBlocks('## H\nтекст\n- a\n- b').map((b) => b.type), ['h2', 'p', 'ul'])
})

test('paste from Word or a site keeps structure and drops styles', async () => {
  const { JSDOM } = await import('jsdom')
  const { htmlToMarkdown, htmlHasStructure } = await import('../src/components/richText.js')
  const md = (html) => htmlToMarkdown(new JSDOM(html).window.document.body)
  const html = '<h1>Одноразки</h1><p style="color:red">Рідина <b>вже</b> всередині, <i>без</i> заправки. <a href="https://vapora.pp.ua/catalog">Каталог</a></p><ul><li>Elf Bar</li><li>Lost Mary<ul><li>MO5000</li></ul></li></ul><ol><li>Відкрити</li><li>Затягнутись</li></ol><script>alert(1)</script>'
  assert.equal(md(html), '## Одноразки\n\nРідина **вже** всередині, *без* заправки. [Каталог](https://vapora.pp.ua/catalog)\n\n- Elf Bar\n- Lost Mary\n  - MO5000\n\n1. Відкрити\n2. Затягнутись')
  // Google Docs обгортає все в <b style="font-weight:normal"> — це не жирний.
  assert.equal(md('<b style="font-weight:normal"><p><span style="font-weight:700">Важливо</span>: текст</p></b>'), '**Важливо**: текст')
  assert.equal(md('<p><a href="javascript:alert(1)">клік</a></p>'), 'клік', 'unsafe links become plain text')
  assert.ok(htmlHasStructure('<p>a</p>'))
  assert.ok(!htmlHasStructure('<span>plain</span>'))
})
