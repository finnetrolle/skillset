# Пакет анализа

CLI работает с local source внутри Git repository; другие трекеры сначала
предоставляют полный source по штатным правилам проекта. Пакет хранится вне
рабочих tracked/untracked файлов, предпочтительно в canonical Git common-dir.
Команды только читают код и source; пишут evidence в переданный bundle.
Python 3.10+ и Git обязательны; сторонних Python packages не требуется.

```sh
python <skill-directory>/scripts/council.py begin --repo <checkout> --source specs/issues/<issue>.md --base-ref origin/main --bundle <absolute-packet> --execution-mode analysis_only --request-ref <human-message-id-or-link> --amendments <absolute-amendments.md> --exclude .DS_Store
python <skill-directory>/scripts/council.py snapshot --repo <checkout> --bundle <absolute-packet>
python <skill-directory>/scripts/council.py seal --repo <checkout> --bundle <absolute-packet>
python <skill-directory>/scripts/council.py check --repo <implementation-checkout> --bundle <absolute-packet> --mode start
python <skill-directory>/scripts/council.py check --bundle <absolute-packet> --mode integrity
```

`begin` записывает `inputs.json`, неизменяемые `source.md`, `amendments.md`
и pending `decision.json`. Передай execution-mode из действительного поручения;
запись full_cycle в JSON не создаёт авторизации. Повторный begin с теми же
inputs - no-op; отличающиеся inputs требуют нового bundle.
`snapshot` доказывает текущую свежесть inputs без решения. `seal` валидирует
готовое решение и отчёты, затем пишет immutable `manifest.json` с checksum
всех файлов. Новый `full_cycle` требует отчёт проверки плана для `accepted`.
`check start` требует accepted с этим отчётом, проверяет сохранность пакета и
равенство code/source/base актуальному checkout. `check integrity` проверяет
сохранность принятого пакета после начала разрешённой реализации; свежесть
текущих требований дополнительно проверяет координатор через amendments ledger.

Exit 0: успешная операция/accepted gate; 1: неполный, blocked, stale или
повреждённый пакет; 2: неверные аргументы/вход. Структурированный stdout -
TOON с status, bundle, snapshot и/или actionable error. No-args показывает
tool identity и отсутствие выбранного bundle. Каждый command имеет --help.

Каждый отчёт: `reports/round-<N>-<role>.json`, role из architecture/development/qa,
N из 0/1/2. Обязательные поля:

```json
{
  "role": "development",
  "round": 0,
  "inputs_digest": "<digest-from-inputs.json>",
  "verdict": "approve",
  "proposal": "Конкретный подход со ссылками на прочитанный код",
  "evidence": ["path:line и наблюдаемое текущее поведение"],
  "risks": ["Риск или явное обоснование его отсутствия"],
  "concerns": []
}
```

Вердикт: approve/concerns/blocked. Concern содержит уникальный в своей роли
`id`, `blocking` boolean и непустой `reason`. QA proposal содержит сценарии
и oracles; architecture - границы, альтернативы и последствия; development -
затронутые места, переиспользование и зависимости порядка. Markdown report
можно дополнительно сохранить, но JSON должен содержать сам аргументированный
результат, а не одну ссылку на «всё проверено».

Итоговый `decision.json` пишет только модератор:

```json
{
  "status": "accepted",
  "round": 0,
  "inputs_digest": "<digest-from-inputs.json>",
  "approach": "Выбранное решение",
  "rationale": "Почему оно соответствует задаче и текущему коду",
  "alternatives": ["Рассмотренная альтернатива и причина выбора"],
  "steps": ["Конкретное изменение, место, цель и порядок"],
  "requirements": ["Каждое требование/критерий и покрывающий шаг/проверка"],
  "tests": ["Stimulus, public seam, expected result, independent oracle"],
  "dispositions": [
    {"role":"architecture", "id":"A1", "resolution":"resolved", "reason":"Ответ на конкретное возражение"}
  ],
  "open_questions": []
}
```

Status: accepted/needs_input/blocked. Для needs_input/blocked заполни
open_questions конкретными вопросами/блокерами. Disposition для каждого
concern текущего раунда: resolved/accepted_tradeoff/unresolved и reason.
Blocking concern допускает только resolved перед accepted; tradeoff
применяется к неблокирующим замечаниям. Отчёты всех раундов до итогового
должны сохраниться; manifest включает их, source, amendments, inputs и решение.

## Отчёт проверки плана

Роль `development` пишет `reports/builder-check.json` отдельным проходом
по [протоколу проверки](protocol.md#проверка-плана-глазами-исполнителя).
В `decision_sha256` укажи SHA-256 байтов `decision.json`, которые изучил.
Сними хеш через `shasum -a 256` до чтения и сверь его после проверки. При
изменении файла прочитай новую версию. В `reviewed` укажи конкретные шаги,
решения и пограничные сценарии, которые проверил.

```json
{
  "decision_sha256": "<sha256-of-reviewed-decision.json>",
  "reviewed": "Сверены переход состояния в шаге 2 и ожидаемый результат повторного вызова в tests.",
  "open_findings": []
}
```

Для незакрытых находок запиши в `open_findings` непустые строки с конкретным
пробелом. Accepted с отчётом требует пустой список и точный хеш. `seal`
включает отчёт в manifest принятого пакета. Для нового старта из ранее
запечатанного пакета без отчёта подготовь новый пакет. Такой архив и пакет
`analysis_only` без отчёта доступны через `check integrity`.

Механическая проверка подтверждает форму, полноту трёх перспектив, сохранность
и свежесть. Она сверяет отчёт с точными байтами решения и проверяет открытые
находки. Содержательное покрытие требований, качество решения и реальные
полномочия проверяют участники и координатор, это не доказуемо одним JSON.
