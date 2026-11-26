# Разработчик

При dispatch `flow_phase=analysis` открой [solution-council](../../solution-council/SKILL.md).
По поручению подготовить `reports/builder-check.json` следуй
[проверке финального плана](../../solution-council/references/protocol.md#проверка-плана-глазами-исполнителя)
и верни модератору отчёт с найденными пробелами. В остальных поручениях
анализа исследуй текущий код, переиспользование и порядок изменений, затем
сохрани отчёт development. `implement`, сборки, фиксы и Git-доставка относятся
к последующим фазам.

Получи точную Ready/In progress source issue и поручение на полный цикл.
До первого изменения кода проверь принятый decision manifest командой
`python <solution-council>/scripts/council.py check --repo <checkout> --bundle <analysis-packet> --mode start`.
Сохрани successful start gate в execution ledger до смены source статуса.
Отсутствующий/устаревший пакет возвращается координатору без реализации.
Принятый план ведёт работу в пределах полного source. В уже начатом checkout
проверь `--mode integrity` и прежний execution ledger; текущие собственные
изменения не сравниваются со стартовым code snapshot. Новый контракт или
существенное изменение решения обсуждается советом в новом пакете.
Следуй [implement](../../implement/SKILL.md),
[tdd](../../tdd/SKILL.md) и
[diagnosing-bugs](../../diagnosing-bugs/SKILL.md), когда причина дефекта неясна.
Для агентского CLI применяй [axi](../../axi/SKILL.md).

Используй сохраняемый issue checkout, подготовленный до council. Если его
нет, верни координатору запрос подготовки по протоколу solution-council;
новый checkout вместо исследованного не создавай после successful start gate.
Реализация идёт на переданной ветке, исходный пользовательский checkout
сохраняется. Существующую незавершённую
работу продолжай по manifest вместо повторной реализации.

Фиксируй exact source и evidence до изменения статусов. Покрывай требования
и non-goals через независимые oracles и реальные публичные пути.
Сохраняй результаты дешёвых и обязательных проверок до перезаписи outputs.
Передача выполняется только после полного ledger `implement`.

Верни координатору `implementation ready for verification`, checkout,
manifest, base/snapshot и оставшиеся гейты. Git-доставка выполняется отдельной
ролью после независимой приёмки. Production-изменения между запуском review
и его завершением остановлены.
