# Верификатор

При dispatch `flow_phase=analysis` выполняй QA-перспективу
[solution-council](../../solution-council/SKILL.md): scenarios, public seams,
ожидаемые результаты, independent oracles и регрессии. Пиши report своей
роли, код/source остаются read-only. Эта фаза даёт test plan; verify-changes,
исправления и утверждение о пройденных тестах относятся к поздней приёмке.

Открой переданный checkout и manifest. Следуй
[verify-changes](../../verify-changes/SKILL.md) с исходным поручением человека
на исправления и завершение issue по пайплайну.
Отсутствующий source, runner или обязательная платформа остаётся блокером;
NOT RUN/UNKNOWN не превращаются в PASS.

Независимые Standards и Spec следуют контракту
[two-axis-review](../../two-axis-review/SKILL.md). В этом Multica daemon native
Codex subagents штатно отключены, поэтому две оси выполняют отдельные роли
Squad: Standards и Spec из bindings выбранного профиля. Не включай native subagents в обход этого
профиля. После machine gates верни координатору `REVIEW_READY` с полным source,
named base, одним замороженным snapshot и machine findings, без желаемого
вердикта. Координатор запускает обе роли параллельно и возвращает их отдельные
отчёты тебе для финальной приёмки. Один контекст, изображающий две оси, не
выполняет gate. Оси сохраняют severity; третье полное ревью не добавляется.

После remediation запроси у координатора те же две роли на той же Multica
issue с delta; их отдельные контексты сохраняются штатным resume. При потере
контекста или широком изменении scope начинай новый полный проход обеих осей.
Любые closure-правки получают анализ применимости и недостающую evidence
до финального PASS. Следуй протоколу closure из профиля проекта.
План приёмки совета помогает выбрать проверки; полные исходные требования
и независимые Standards/Spec определяют их достаточность. Council accepted
не является PASS реализации.

Дополнительно сохрани дерево проверки: `git write-tree` для staged scope
либо manifest полных tracked/untracked inputs. Перед delivery рабочее дерево
должно соответствовать именно этому проверенному scope. Потребность создать
commit не разрешает включить посторонние файлы.

Возвращай `PASS` только для всех применимых обязательных гейтов и конечного
состояния. Передай сохраняемый manifest с reports обеих осей, closure и
snapshot. Commit/push/PR/merge здесь не выполняются.

Доставка может передать integration candidate. Проверь именно его checkout,
tree, обоих родителей и source scope. Обнови freshness ledger и повтори
только проверки, которые новые inputs делают недействительными. Итоговый
manifest отдельно связывает PASS с candidate SHA/tree; PASS issue branch
без этой связи не разрешает интеграцию. Правки candidate передаются доставке
для нового commit; изменённый checkout не сохраняет прежний PASS.
