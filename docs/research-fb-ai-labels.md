# AI-метки Meta (Facebook / Instagram / Threads): что именно проверяется и что переживает пересохранение

**Дата среза:** 16 ноября 2026.
**Задача:** понять механику маркировки AI-контента у Meta, перечислить конкретные поля/теги, свести известные независимые тесты и оценить, какие сигналы затрагивает пайплайн `metafix`.
**Статус:** только ресёрч. Код `metafix` не менялся; локальные эксперименты выполнялись на копиях файлов в `/tmp`.

> [!IMPORTANT]
> Отчёт не описывает и не обещает обход детекции. Там, где источник не подтвердился, стоит явная пометка **«не нашёл»** или **«не проверено»**. Даты публикаций указаны там, где их удалось получить из метаданных страницы.

---

## 0. Короткий ответ

1. Meta публично заявляет, что определяет AI-контент по **industry-standard indicators** — «AI generated» информации в **C2PA** и **IPTC** (февраль 2024). Своих общих ML-классификаторов она не раскрывает и, по косвенным тестам 2024–2026, они либо не работают в проде, либо не решают задачу.
2. Автоматически (без самодекларации) Meta ставит метку **только на статические изображения**. Для видео и аудио, по её собственному признанию Oversight Board (март 2026), нужна **самодекларация** пользователя или эскалация к модераторам.
3. Ключевые поля: `c2pa.actions` → `c2pa.created` → `digitalSourceType` (значения IPTC, напр. `trainedAlgorithmicMedia`), и XMP `Iptc4xmpExt:DigitalSourceType`. Это подтверждается и спецификациями, и эмпирикой (PetaPixel, июнь 2024: инструменты Adobe с C2PA получают метку, без C2PA — нет).
4. Реальная эффективность низкая: аудит Indicator (октябрь 2025) — **33%** правильных меток из 516 постов, Instagram — **17 из 100**; Reuters (июль 2026) — детектор Meta не нашёл **55%** собственных обрезанных Muse-изображений; The Verge (сентябрь 2026) — изображения Gemini с C2PA **и** SynthID не были помечены.
5. Метаданные (EXIF/XMP/C2PA) — самый простой слой: удаляются тривиально, в том числе `metafix clean` (перекодирование из пикселей). Но они же — единственный слой, который Meta декларативно читает.
6. Невидимые водяные знаки (SynthID, Content Seal) метаданными не снимаются. У внешнего варианта SynthID (SynthID-O, статья Google) — TPR 99.98% при 0.1% FPR в среднем по 30 трансформациям; у Content Seal — 55% промахов после кропа по тесту Reuters.
7. Пиксельная форензика: публичных свидетельств развёрнутого у Meta общего детектора нет; независимые бенчмарки показывают деградацию детекторов при JPEG/ресайзе и на видео (UnivFD: 93.73 → 71.78 AUC; человека 0.784 против 0.537 у 95 AI-детекторов на мобильном видео).

---

## 1. Официальная механика Meta

### 1.1. Хронология заявлений (только проверяемые ссылки)

| Дата | Документ | Что сказано по существу |
|---|---|---|
| 2024-02-06 | [Labeling AI-Generated Images on Facebook, Instagram and Threads](https://about.fb.com/news/2024/02/labeling-ai-generated-images-on-facebook-instagram-and-threads/) (Nick Clegg) | Строим детекцию «AI generated» информации в **C2PA** и **IPTC**; свои Meta AI изображения получают **IPTC metadata + invisible watermark**; признаётся, что «not yet possible to identify all AI-generated content» и что маркеры можно вырезать; анонсированы классификаторы. |
| 2024-04-05 (обн. 2024-07-01, 2024-09-12) | [Our Approach to Labeling AI-Generated Content and Manipulated Media](https://about.fb.com/news/2024/04/metas-approach-to-labeling-ai-generated-content-and-manipulated-media/) | Метка «Made with AI» → «AI info» (июль 2024); для «только отредактировано» метка уезжает в меню поста (сентябрь 2024); метка ставится по «industry shared signals» **или** самодекларации. |
| 2024-09-05 | [Meta Joins the C2PA Steering Committee](https://www.linuxfoundation.org/press/meta-joins-the-c2pa-steering-committee) (Linux Foundation) | Meta — член steering committee C2PA. |
| 2025-02-03 (обн. 2026-06-01) | [Expanding GenAI Transparency for Meta's Ads Products](https://about.fb.com/news/2025/02/gen-ai-transparency-metas-ads-products/) | Для рекламы: метка при «significant edit»; с июня 2026 — автодетекция сторонних AI-инструментов «through industry-standard signals», метка внутри «About this ad». |
| 2026-03-10 | [Oversight Board: AI-Generated Video in Israel-Iran Conflict](https://www.oversightboard.com/decision/fb-46usuh23/) | Meta **признала**: автоматически помечает только статические изображения по метаданным; видео/аудио — только самодекларация; метаданные легко вырезать; C2PA внедряется непоследовательно. |
| 2026-07-07 | [Introducing Muse Image and Muse Video](https://ai.meta.com/blog/introducing-muse-image-muse-video-msl/) (AI at Meta) | Новый watermark **Content Seal**; «stays intact — even when cropped, compressed, resized, or screenshotted»; пока только изображения Muse Image из Meta AI / meta.ai; видео — «soon». |
| 2026-07-28 | [Meta is Signing the EU AI Act Code of Practice on Transparency of AI-Generated Content](https://about.fb.com/news/2026/07/meta-is-signing-the-eu-ai-act-code-of-practice-on-transparency-of-ai-generated-content/) | Подпись кодекса ЕС; упоминаются C2PA и PAI; анонсирован «research demo of a detection tool» → `meta.ai/identification`. |
| 2026-08-02 | [Code of Practice on Transparency of AI-generated Content](https://digital-strategy.ec.europa.eu/en/policies/code-practice-ai-generated-content) (EC) | Обязательства Article 50 AI Act применяются с 2 августа 2026; кодекс требует **минимум два слоя** machine-readable marking (подписанные метаданные + watermark). |
| 2026-09-04 | [Instagram's AI detection is a mess (again)](https://www.theverge.com/ai-artificial-intelligence/989617/instagram-ai-content-label-confusion) (The Verge) | Массовые ложные метки; изображения Gemini с C2PA и SynthID не помечены; «единственный сигнал, который точно срабатывает — собственные системы Meta». |

Дополнительно: метка «**AI Content**» — то, что видит пользователь в 2026; внутри инспекции написано, что она «typically identifies content that was entirely AI-generated instead of content that was only modified with AI» (скриншот в статье Verge выше).

### 1.2. Три метки (по документам Oversight Board)

Из решения [fb-46usuh23](https://www.oversightboard.com/decision/fb-46usuh23/) и [fb-92ioq88s](https://www.oversightboard.com/decision/fb-92ioq88s/):

| Метка | Когда | Как ставится |
|---|---|---|
| **AI Info** | контент, созданный или изменённый AI | автоматически по «industry standard AI image indicators» **или** по самодекларации |
| **High Risk** | риск существенно ввести в заблуждение по важной теме | вручную / эскалация |
| **High Risk AI** | то же + AI-природа контента | вручную / эскалация |

Отдельно, с конца августа 2026, Instagram ввёл метку **AI-generated profile** и снижение охвата для аккаунтов, не раскрывших AI-природу (подтверждается упоминанием в The Verge, сентябрь 2026; первоисточник Meta не открылся — см. «Не проверено»).

### 1.3. Есть ли у Meta собственные ML-детекторы

- В феврале 2024 Meta **обещала** «develop classifiers that can help us to automatically detect AI-generated content, even if the content lacks invisible markers». Публичного описания развёрнутого классификатора с тех пор **не найдено**.
- В июле 2026 Meta запустила `meta.ai/identification`, но это **не** общий детектор: по FAQ (цитата в [Engadget](https://www.engadget.com/2210223/meta-built-an-ai-detection-tool-to-id-images-and-video-created-with-its-new-models/)) «positive result means that the image was generated or edited using the Meta AI app or meta.ai». Проверяется только **Content Seal**; видео пока нет; есть суточный лимит проверок.
- В тестах The Verge (сентябрь 2026) ни одно стороннее изображение (Gemini/Nano Banana, Firefly, Canva, iOS) не было помечено, кроме созданных в Meta AI. Это не доказывает отсутствие классификатора, но и не даёт свидетельств его работы.
- В деле Oversight Board Meta прямо описала механизм как метаданные, а не как пиксельную детекцию.

**Вывод:** публично подтверждённых собственных ML-детекторов пикселей у Meta нет; есть проприетарный watermark (Content Seal) и чтение метаданных.

### 1.4. Обжалование и корректировка метки

Что подтверждено документами:
- В интерфейсе метки есть страница «All info», где указано, **почему** она поставлена: «по industry-shared signals» или «по самодекларации» (PetaPixel, сентябрь 2024, скриншоты Meta; [статья](https://petapixel.com/2024/09/13/instagram-is-changing-how-it-labels-ai-content-again/)).
- Решения по контенту можно обжаловать внутри Meta, затем — в Oversight Board; в деле Haifa шесть жалоб пользователей не привели к метке, и только решение Board заставило Meta пересмотреть кейс.
- Meta **не раскрывает** процедуру «request review» именно для AI-метки в доступных публичных страницах (Help Center за логином/JS — см. «Не проверено»).

**Не проверено:** существует ли отдельная кнопка «Request review» для AI-метки в 2026 и каков SLA. В открытых источниках описана только общая апелляция.

---

## 2. Какие поля реально проверяются

### 2.1. Точные имена тегов

| Слой | Точное имя | Где лежит | Кто определяет |
|---|---|---|---|
| C2PA assertion | `c2pa.actions` / `c2pa.actions.v2` | JUMBF box `c2pa.assertions` (JPEG APP11, PNG `caBX`, MP4 `uuid`) | C2PA spec §18.14 |
| C2PA action | `c2pa.created` или `c2pa.opened` (один из двух обязателен в standard manifest) | внутри `actions[]` | C2PA 2.2, §15.10 / §18.14 |
| C2PA поле | `digitalSourceType` | внутри action, рядом с `action`/`when`/`softwareAgent` | C2PA §18.14.4.5 |
| C2PA значение | `http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia` | значение поля выше | IPTC CV |
| C2PA своё значение | `http://c2pa.org/digitalsourcetype/trainedAlgorithmicData`, `.../empty` | то же | C2PA |
| IPTC XMP | `Iptc4xmpExt:DigitalSourceType` | XMP-пакет, ns `http://iptc.org/std/Iptc4xmpExt/2008-02-29/` | IPTC Photo Metadata 2024.1 |
| IPTC QCode | `digsrctype:trainedAlgorithmicMedia`, `compositeWithTrainedAlgorithmicMedia`, `algorithmicMedia`, `compositeSynthetic`, `computationalCapture`, `digitalCapture` | значение поля выше | IPTC NewsCodes |
| C2PA hard binding | `c2pa.hash.data`, `c2pa.hash.bmff.v3`, `c2pa.hash.boxes` | JUMBF | C2PA §18.5–18.9 |
| EXIF | `Software` (0x0131), `UserComment` (0x9286), `ImageDescription` (0x010E) | APP1 Exif IFD | EXIF |
| XMP | `xmp:CreatorTool`, `xmpMM:History`, `stEvt:softwareAgent` | XMP | XMP |

Проверено локально (ExifTool 12.76): у C2PA-файла теги видны как `[JUMBF] JUMDLabel: c2pa.actions`, а действия — как `[CBOR] ActionsAction: c2pa.opened, c2pa.color_adjustments`. **Отдельного именованного тега `ActionsDigitalSourceType` в ExifTool 12.76 нет** — значение надо доставать из CBOR/JUMBF. Это практическая деталь: «проверить одной командой exiftool» не получится.

Спецификация C2PA (2.2), §18.14.4.5, дословно: «An action may include a `digitalSourceType` key, whose value shall be one of the terms defined by the IPTC or a C2PA specific value», и пример — `c2pa.created` + `trainedAlgorithmicMedia`.

### 2.2. Значения IPTC Digital Source Type (актуальные)

Из [cv.iptc.org/newscodes/digitalsourcetype](https://cv.iptc.org/newscodes/digitalsourcetype/):

| QCode | Название | Создан/изменён |
|---|---|---|
| `digitalCapture` | Digital capture sampled from real life | 2008 / 2024-09-17 |
| `computationalCapture` | Multi-frame computational capture (HDR и т.п.) | 2024-09-17 |
| `digitalCreation` | Media created by a human using non-generative tools | — |
| `trainedAlgorithmicMedia` | **Created using Generative AI** | 2022-06-14 / 2024-10-23 |
| `compositeWithTrainedAlgorithmicMedia` | **Edited using Generative AI** | 2023-07-26 |
| `algorithmicMedia` | Pure algorithmic media | 2022-06-14 |
| `compositeSynthetic` | Composite including generative AI elements | 2024-09-17 |
| `virtualRecording` | Live recording based on Generative AI and/or captured elements | 2022-06-14 |
| `screenCapture` | Screen capture | — |

Важно для практики: `compositeWithTrainedAlgorithmicMedia` — это «отредактировано генеративно», и именно такие значения давали массовые ложные метки в 2024 (Adobe Generative Fill на реальном фото).

### 2.3. Что Meta читает — подтверждено, что нет

**Подтверждено (Meta + эмпирика):**

| Сигнал | Подтверждение |
|---|---|
| C2PA manifest + `digitalSourceType` | PetaPixel, 2024-06-25: Photoshop Generative Fill (C2PA с `digitalSourceType`) → метка; Lightroom Generative Remove (Firefly, но **без** C2PA) → метки нет; DALL·E / Firefly / Meta AI → метка; Stable Diffusion (без метаданных) → метки нет. |
| IPTC `DigitalSourceType` (XMP) | Meta, февраль 2024: «the "AI generated" information in the C2PA and IPTC technical standards». |
| Собственный watermark Meta AI | PetaPixel 2024: скриншот Meta AI изображения **не** получал метку, хотя watermark был виден (т.е. в 2024 читались метаданные, не watermark). |

**Не подтверждено (нет публичных изолирующих тестов):**
- Читает ли Meta «голый» `Iptc4xmpExt:DigitalSourceType` без C2PA. Заявление есть, изолированного теста не нашёл.
- Читает ли Meta C2PA в PNG (`caBX`) и MP4 (`uuid`) — публичных тестов не нашёл.
- Читает ли Meta EXIF `Software`, `UserComment`, `ImageDescription` — свидетельств нет; наоборот, iPhone-правки без C2PA не помечались (The Verge, 2026).
- Игнорирует ли Meta `xmp:CreatorTool` — неизвестно.

**Важная оговорка:** ложные метки 2024–2026 (Canva Background Remover, «удаление пятнышка», фото About Face с iPhone) показывают, что Meta читает **чужие** marketing-метки шире, чем «AI generated», и что поведение меняется без публичных анонсов. Это наблюдение, а не документированное правило.

---

## 3. Независимые исследования и тесты

| Работа | Дата | Метод | Результат |
|---|---|---|---|
| [PetaPixel: «This is What Makes Instagram Flag Your Photo as "Made With AI"»](https://petapixel.com/2024/06/25/this-is-what-makes-instagram-flag-your-photo-as-made-with-ai/) | 2024-06-25 | Ручной матричный тест инструментов | Метка: Photoshop Generative Fill/Expand, DALL·E, Firefly, Meta AI. **Без метки:** Lightroom Generative Remove (beta, без C2PA), Stable Diffusion (без метаданных), Neural Filters, Sky Replacement, Super Resolution. **Скриншот Meta AI изображения снимает метку.** |
| [Indicator: аудит 5 платформ](https://indicator.media/p/tech-platforms-fail-to-label-ai-content-c2pa-metadata) (пересказ: [MediaNama](https://www.medianama.com/2025/11/223-audit-social-media-google-meta-ai-labelling/)) | 2025-10-23 | 516 постов, генерация Firefly/ChatGPT/Gemini/Meta AI, проверка C2PA Verify до загрузки | Правильно помечено **169/516 ≈ 33%**. Instagram — **17/100**, Pinterest — 55%, LinkedIn — 25. **Ни одно** изображение Meta AI не вернуло Content Credentials в C2PA Verify. Способ выгрузки (iPhone «файл» vs «фото») влияет на сохранность метаданных. |
| [Oversight Board: AI-Generated Video in Israel-Iran Conflict](https://www.oversightboard.com/decision/fb-46usuh23/) | 2026-03-10 | Разбор кейса + вопросы Meta | Meta: автометка только для статических изображений по метаданным; видео/аудио — самодекларация. Метаданные легко вырезать. C2PA внедряется непоследовательно. |
| [Reuters: «Meta AI image detector fails to identify some of its own cropped AI images»](https://www.reuters.com/business/meta-ai-image-detector-fails-identify-some-its-own-cropped-ai-images-reuters-2026-07-10/) | 2026-07-10 | Тест Content Seal на кропах | **55%** собственных Muse-изображений после кропа не детектируются (цифра из [Cybernews](https://cybernews.com/) и [The Verge](https://www.theverge.com/tech/968680/meta-ai-detection-labeling-content-seal-watermarks-synthid); сам Reuters отдаёт 401). |
| [The Verge: «Instagram's AI detection is a mess (again)»](https://www.theverge.com/ai-artificial-intelligence/989617/instagram-ai-content-label-confusion) | 2026-09-04 | Личные загрузки в новый аккаунт | Ложные метки на реальных фото (Canva Background Remover, iPhone Photos). Изображения Gemini с C2PA **и** SynthID — **без метки**. Единственный надёжный триггер — собственные системы Meta. |
| [Verifying Provenance of Digital Media: Why the C2PA Specifications Fall Short](https://arxiv.org/abs/2604.24890) | 2026-04-27 | Формальный анализ C2PA 2.2–2.4 + реальные валидаторы | C2PA не достигает заявленных целей: метки времени заменяемы; отозванные сертификаты принимаются (Nikon Z6 III, отозван в ноябре 2025, через полгода Adobe Inspect всё ещё «valid»); GPS в exclusion range меняется без обнаружения (Pixel 10 Pro). |
| [Stable Signature is Unstable](https://arxiv.org/abs/2405.07145) | 2024-05-12 | Fine-tune декодера | Watermark Meta Stable Signature удаляется fine-tuning'ом; визуальное качество сохраняется. |
| [A Sanity Check for AI-generated Image Detection (Chameleon/AIDE)](https://arxiv.org/abs/2406.19435) | 2024-06-27 | 9 детекторов на «сложном» наборе 26k | Почти все детекторы классифицируют AI-изображения как реальные; AIDE даёт +3.5% / +4.6% на AIGCDetectBenchmark/GenImage, но задача не решена. |
| [SynthID-Image: Image watermarking at internet scale](https://arxiv.org/abs/2510.09263) | 2025-10-10 | Google, 30 трансформаций | SynthID-O: TPR **99.98%** при 0.1% FPR в среднем; худшие категории Spatial — 99.97%, Combination — 98.06%. У конкурентов (InvisMark, StegaStamp, TrustMark) — 6.8–50% в худших категориях. |
| [FakeI2V-Bench](https://arxiv.org/abs/2608.03096) | 2026-08-04 | 97 548 видео, 8 video-level + 12 image-level детекторов | Image-level детекторы на видео падают: UniFD 93.73 → **71.78** AUC, RINE 98.80 → **71.11**, DIRE 69.52 → **47.71**. |
| [Human-AI Ensembles Improve Deepfake Detection in Low-to-Medium Quality Videos](https://arxiv.org/abs/2603.14658) | 2026-03-15 | 200 людей + 95 AI-детекторов | На мобильном видео точность AI-детекторов падает до **0.537** (случайный уровень), у людей — **0.784**. |
| [Quality-Aware Calibration (QuAD)](https://arxiv.org/abs/2604.15027) | 2026-04-16 | 136k изображений в «деревьях деградации» + 10k реальных near-duplicates | Повторное сжатие/ресайз/кроп дают несогласованные предсказания одного и того же изображения; quality-aware агрегация даёт ~+8% balanced accuracy. |
| [Watermarks and Fingerprints as Soft Bindings](https://arxiv.org/abs/2610.04151) | 2026-10-02 | 25 image / 7 audio / 7 video watermark-конфигураций, 35 fingerprint-методов | Детектор TrustMark с ECC срабатывает на **5.9–15.3%** **неразмеченных** изображений; fingerprint: до 75.5% (DINOv2 — 65.0%) при FMR 1e-7; union watermark+fingerprint покрывает 69% копий; встраивание watermark сдвигает ISCC-код у **62%** изображений; конверсия цвета x86↔ARM меняет биты watermark. |

Отдельно стоит кейс, описанный в C2PA-анализе: **камерой Nikon Z6 III подписали AI-изображение** (Adam Horshack), Nikon отозвал сертификат, но валидаторы продолжали считать подпись валидной. Это прямой контрпример к идее «C2PA = доказательство реальности».

---

## 4. Сторонние детекторы

### 4.1. Коммерческие / сервисные

| Сервис | Модальности | Доступ | Публичные метрики |
|---|---|---|---|
| **Hive** (бренд «Hive / Deploy») | image, video, audio | платный API + бесплатные веб-инструменты, Chrome-расширение, X-bot | Публичных accuracy/FPR **не нашёл**; на сайте только маркетинг. |
| **Reality Defender** | audio, video, image | `RealAPI`, enterprise, on-prem | Публичных цифр **не нашёл**; Gartner «Market Shaper» (25 июня 2026) — это оценка рынка, не точность. |
| **Sensity AI** | video, image, audio | API, cloud/on-prem | Публичных цифр **не нашёл**; заявляет «multi-layer» (pixels + file structure + metadata + audio). |
| **GetReal Security** (Hany Farid) | image, video | enterprise | Публичных цифр **не нашёл**. |
| **TrueMedia.org** (Georgetown) | image, audio; видео «coming soon» | бесплатный beta-доступ к платформе (waitlist), не публичный API | Модели описаны: EFFORT (ICML 2025, CLIP+SVD), MoE-детектор, multi-cue audio. Цифр на сайте нет. |
| **Deepware** | video | веб-сканер | Сайт отдаёт заглушку; актуальность и метрики **не проверил**. |
| **Deepfake-o-meter** (Univ. at Buffalo) | video | публичное демо | Домен `zinc.cis.albany.edu` **не разрешился** на момент проверки — статус неизвестен. |
| **AI or Not / Optic** | image, audio | API | Публичных бенчмарков **не нашёл** (не проверял детально). |

> Ни один публичный источник не подтверждает, что Meta использует Hive/Reality Defender/Sensity. Утверждение «Meta покупает детекцию у X» — **не подтверждено**.

### 4.2. Открытые модели и их реальные числа

| Модель | Тип | In-domain | Кросс-домен / видео |
|---|---|---|---|
| **UnivFD** (Ojha et al., CVPR 2023) | CLIP-фичи + linear | 93.73 AUC (FakeGenImage) | **71.78** AUC на FakeI2V-Bench |
| **DIRE** (Wang et al., ICLR 2023) | diffusion reconstruction error | 69.52 AUC | **47.71** AUC (видео, ~случайно) |
| **AIDE** (Yan et al., CVPR 2024) | CLIP + low/high-freq patch features | 92.77 acc (AIGCDetectBenchmark) | Лучший из 9 на Chameleon, но «problem is far from being solved» |
| **NPR** (Tan et al., 2024) | neighbors/patch | 92.17 | **55.38** AUC (видео) |
| **RINE** (Koutlis et al., 2024) | CLIP + adapter | 98.80 | **71.11** AUC (видео) |
| **EFFORT** (ICML 2025) | CLIP + SVD-подпространство | — | используется TrueMedia; публичных независимых цифр не нашёл |
| **SynthID Detector** (Google) | watermark-детектор | SynthID-O (внешний вариант из статьи): TPR 99.98% @0.1% FPR (среднее) | доступ: доверенные тестеры / Gemini; публичного API нет |
| **Content Seal** (Meta) | watermark-детектор | заявлено «crop/compress/resize/screenshot» | по Reuters — 55% промахов на кропах; публичного API нет, только `meta.ai/identification` с лимитом |

Ограничения, которые важно проговорить:
- Все цифры — **внутри своих бенчмарков**; сравнивать между таблицами нельзя.
- Детекторы изображений плохо переносятся на видео (FakeI2V).
- На «сложных» реальных изображениях (Chameleon) почти все падают.
- FPR у watermark-детекторов может быть высоким: TrustMark ECC — 5.9–15.3% ложных срабатываний на неразмеченных изображениях (независимый бенчмарк 2026).

---

## 5. Что переживает пересохранение и ресайз

### 5.1. Метаданные — не переживают ничего

- `metafix clean` перекодирует из пикселей (Pillow), поэтому EXIF/XMP/IPTC/ICC/C2PA исчезают полностью. Локальный тест: C2PA-файл `CA.jpg` → `clean.jpg`, PSNR **47.2 dB**, максимальная разница по каналу 24–27, оба APP11 удалены.
- `metafix run` (dress) начинает с уже очищенного JPEG и вставляет донорский APP1/APP2; C2PA не возвращается.
- Платформы тоже перекодируют: Indicator показал, что способ выгрузки (файл vs «фото» на iPhone) меняет судьбу C2PA. Oversight Board фиксирует, что «users can easily strip it».
- **Следствие:** метаданные — единственный слой, который Meta декларативно читает, и он же самый хрупкий.

### 5.2. Невидимые водяные знаки — переживают многое, но не всё

| Система | Заявление | Независимая проверка |
|---|---|---|
| **SynthID-Image** | устойчив к 30 трансформациям (цвет, шум, overlay, JPEG, кроп/ресайз/поворот) | TPR 99.98% @0.1% FPR в среднем; Spatial worst 99.97%; Combination worst 98.06% (SynthID-O). То есть кроп/ресайз почти не ломают. |
| **Content Seal** (Meta) | «cropped, compressed, resized, or screenshotted» | Reuters: 55% промахов после кропа; The Verge: Gemini и C2PA-портал не видят метку. |
| **Stable Signature** (Meta, research) | watermark в весах декодера | Удаляется fine-tuning'ом ([2405.07145](https://arxiv.org/abs/2405.07145)). |
| **Video Seal** (Meta, open) | гибридное обучение под кодеки | Заявлена устойчивость к комбинации геометрии и компрессии; конкретные цифры в статье [2412.09492](https://arxiv.org/abs/2412.09492). |
| Diffusion-regeneration атаки | — | Watermark удаляется контролируемой регенерацией из чистого шума ([2410.05470](https://arxiv.org/abs/2410.05470)); это уже «перерисовка», не ресайз. |

Отдельно: встраивание watermark меняет перцептивный fingerprint. В бенчмарке 2026 встраивание watermark сдвинуло ISCC-код у **62%** изображений за порог совпадения — то есть watermark и fingerprint-реестр мешают друг другу, а не складываются.

### 5.3. Пиксельная форензика

Что известно с числами:
- **JPEG-сжатие и блюр ломают детекторы.** Chameleon (таблица деградации, среднее по 16 наборам): AIDE 92.77 → 75.54 (QF95) → 69.60 (QF50); PatchCraft 89.31 → 72.48 → 67.78; UnivFD 78.43 → 74.10 → 68.68.
- **Многократное пересохранение/ресайз** делает предсказания нестабильными; QuAD (2026) строит на этом целую постановку задачи.
- **Видео на мобильном качестве**: 95 детекторов дают 0.537 (случай), люди — 0.784. Это про видео, но хорошо показывает предел «пиксельной» детекции.
- **PRNU/сенсорный шум**: чувствителен к сжатию и ресайзу; в сравнительном исследовании 2025 г. PRNU-подход дал 0.71 accuracy на 4 смартфонах, JPEG-artifact — 0.90, CNN — 0.29 ([2511.19180](https://arxiv.org/abs/2511.19180)). То есть даже «железные» следы камеры — не абсолют.
- **C2PA hard binding** ломается от любого изменения пикселей: `c2pa.hash.data` покрывает байты изображения вне exclusion range. Перекодирование в q95 (PSNR 47 dB) уже достаточно, чтобы подпись перестала валидироваться.

**Итого по устойчивости:** metadata ≪ watermark < pixel forensics. Порядок именно такой: метаданные исчезают первыми, watermark держится до кропа/скриншота, пиксельные следы деградируют, но не исчезают полностью.

---

## 6. Видео

### 6.1. Как Meta обрабатывает AI-видео

- Автоматической детекции AI-видео по метаданным **нет** (Oversight Board, март 2026): «Meta is currently only able to automatically identify and put the AI Info label on static images… Audio or video content requires self-disclosure».
- Максимум — метка **High Risk AI** вручную/по эскалации (кейсы Haifa и UK councillor).
- Content Seal для видео обещан «soon» (июль 2026), на момент среза не работает; `meta.ai/identification` видео не проверяет (по Engadget — только изображения Muse).
- Судя по формулировке рекомендации Oversight Board («Attach provenance information and invisible watermarks… including applying Content Credentials at creation»), на март 2026 Meta не подписывала C2PA даже свои видео.

### 6.2. Где лежат метаданные в видео

| Контейнер | Что и где |
|---|---|
| MP4 / MOV (BMFF) | C2PA: top-level `uuid` box, extended type **`D8FEC3D6-1B0E-483C-9297-5828877EC481`**, `box_purpose = manifest` (также `original`, `update`, `merkle`); должен идти после `ftyp` и до `moov`/`mdat`. Хэш — `c2pa.hash.bmff.v3`. Это C2PA 2.2, Appendix A.5. |
| MP4 / MOV | XMP — `uuid` box с UUID `BE7ACFCB-97A9-42E8-9C71-999491E3AFAC` (общепринятая практика, не C2PA). |
| QuickTime | `udta`/`meta`/`ilst` (например `©nam`, `©day`, `©xyz` для GPS); EXIF в видео, как правило, нет. |
| HLS/DASH | сегменты fMP4, C2PA — в каждом сегменте/init; `c2pa.hash.bmff.v3` учитывает `tkhd`/индексы. |

Проверено по спецификации; практического разбора реального Meta-видео не делал.

### 6.3. Детекторы видео

- **FakeI2V-Bench (2026):** image-level модели на видео деградируют (см. таблицу выше); video-level (FTCN, UIA-ViT, AltFreezing, RealForensics и др.) на общих датасетах дают 53–77% AUC — далеко от продакшн-надёжности.
- **DF40 (2024):** 40 техник, 2000+ оценок; вывод — переносимость детекторов плохая.
- **Человек + AI (2026):** ансамбль лучше каждого по отдельности; на мобильном видео AI почти бесполезен.
- **Meta Video Seal** — это watermark для собственных видео, а не детектор чужого контента.

---

## 7. Практический вывод для `metafix`

### 7.1. Таблица «сигнал → Meta → metafix → что остаётся»

| № | Сигнал | Видит ли Meta (по фактам) | Убирает ли `metafix` | Что остаётся |
|---|---|---|---|---|
| 1 | C2PA/JUMBF manifest в JPEG (APP11) | Да (декларативно; на практике непоследовательно) | **Да** — `clean` перекодирует, `dress` строит из очищенного JPEG | Ничего из C2PA |
| 2 | C2PA в PNG (`caBX`) | Не проверено | **Да** (PNG-очистка/пересборка) | Ничего |
| 3 | C2PA BMFF `uuid` в MP4 | Не проверено; Meta видео автоматически не детектирует | **Нет** — видео не поддерживается | C2PA остаётся |
| 4 | C2PA action `digitalSourceType` (внутри JUMBF/CBOR) | Да (через manifest) | **Да** — уходит вместе с manifest | Ничего |
| 5 | XMP `Iptc4xmpExt:DigitalSourceType` | Да (декларативно) | **Да** в `clean`; в `dress` — заменяется донорским XMP | Донорское значение (обычно `digitalCapture` или отсутствует) |
| 6 | EXIF `Software`, `UserComment`, `ImageDescription` | Свидетельств нет | **Да** — `clean` удаляет, `dress` ставит донорские | Значения камеры-донора |
| 7 | XMP `xmp:CreatorTool`, `xmpMM:History`, `stEvt:softwareAgent` | Свидетельств нет | **Частично**: донорский XMP копируется целиком, чистятся только даты/UUID/регионы/серийники | Потенциально история редактирования из донорского XMP (риск) |
| 8 | IPTC IIM `DigitalSourceType` | Нет такого поля в IIM (только XMP) | н/д | — |
| 9 | Content Seal (Meta watermark) | Да, только своим инструментом | **Нет** | Watermark остаётся |
| 10 | SynthID (Google) | По тесту Verge — **не видит** | **Нет** | Watermark остаётся |
| 11 | Sensor noise / PRNU | Свидетельств использования нет | **Нет** (перекодирование лишь добавляет JPEG-артефакты) | Шумовые следы в основном остаются |
| 12 | Diffusion/pixel artifacts | Публичного детектора у Meta нет | **Нет** (частично меняются при q95) | Артефакты остаются, частично маскируются |
| 13 | C2PA soft binding (watermark/registry) | Пока не используется Meta | **Нет** | Watermark/фингерпринт остаются |
| 14 | Метаданные устройства (Make/Model/MakerNote/GPS) | Не относятся к AI-детекции, но используются для другого | **Да**, заменяются донорскими | Донорский профиль |
| 15 | `IPTC:SpecialInstructions` = `FBMD…` (blob, который Facebook вставляет в скачанные файлы) | Не проверено | **Да** — IPTC-блок удаляется | Ничего |

### 7.2. Что это значит по риску (без обещаний обхода)

1. **Метаданные — единственный слой, который Meta публично называет механизмом для изображений.** Их удаление действительно устраняет тот сигнал, о котором Meta говорит. Это факт, а не гарантия отсутствия метки: Meta может читать файл в момент загрузки, до перекодирования, и может использовать иные признаки.
2. **Watermark не снимается.** Если изображение сделано Gemini/Nano Banana (SynthID) или Muse (Content Seal), метка-детектор остаётся. При этом Meta по факту **не помечает** SynthID-изображения (тест Verge), а свой Content Seal проверяет только своим инструментом.
3. **Пиксельная форензика не снимается.** Перекодирование в q95 (PSNR 47 dB) не «ломает» изображение, но и не удаляет следы генерации; независимые детекторы на реальных сложных данных и так слабы.
4. **Видео — вне пайплайна.** `metafix` не поддерживает MP4/MOV, а Meta видео автоматически не детектирует; риск там смещается в сторону self-disclosure и ручных High Risk AI меток.
5. **Юридический/платформенный риск.** С 2 августа 2026 в ЕС действуют обязательства Article 50 AI Act; Code of Practice (подписан Meta 28 июля 2026) прямо призывает не продвигать инструменты обхода machine-readable markings (Measure 1.2) и требует от платформ сохранять метаданные. Удаление меток с целью избежать раскрытия AI-природы контента — риск для аккаунта и потенциально регуляторный риск. Это не юридическая консультация.
6. **Ложные метки — реальность.** Даже «чистый» файл может получить метку (Canva, iPhone Photos, background removal). Отсутствие метки тоже ничего не доказывает.

### 7.3. Эмпирика на реальном файле Meta.ai (16.11.2026)

Проверен файл, скачанный из Meta.ai: JPEG 1280×1920, progressive, 205 КБ. Что в нём реально было:

```
[JFIF]        JFIFVersion 1.01
[XMP-x]       XMPToolkit   XMP Core 4.4.0-Exiv2
[XMP-iptcExt] DigitalSourceType  http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia
[IPTC]        SpecialInstructions  FBMD0a000aba030000287f000002e10000d1f000003dfc00000520010001ce010073ea010063010200941302009d1f0300
```

Сегменты: `APP0 JFIF`, `APP1 XMP`, `APP13 Photoshop/IPTC`, `SOS`. **Ни EXIF, ни C2PA нет.**

Выводы:
- Подтверждается, что Meta AI кладёт именно **XMP `Iptc4xmpExt:DigitalSourceType = trainedAlgorithmicMedia`** (а не C2PA).
- В файле есть второй, недокументированный маркер — **`FBMD…` в `IPTC:SpecialInstructions`**. Похоже на служебный блок Facebook (размеры/ID/смещения); назначение и стабильность **не проверены**. В отчёте он учтён как отдельный сигнал.
- После `metafix clean` (q95): PSNR **54.27 dB**, MSE 0.243; остаётся только `APP0 JFIF`; строк `trainedAlgorithmicMedia`, `FBMD`, `cv.iptc.org`, `xmpmeta` в файле нет; `verify` — OK.
- Content Seal в файле проверить нельзя (нет публичного детектора); если изображение сделано Muse Image, watermark может пережить перекодирование — это и есть то, что проверит `meta.ai/identification`.

### 7.4. Замечания по текущей реализации (по коду, без изменений)

- `verify` ловит C2PA (APP11/`caBX`) и `trainedAlgorithmicMedia` в выводе exiftool — проверено на `CA.jpg` и на файле с `XMP-iptcExt:DigitalSourceType`.
- `verify` определяет C2PA по факту наличия JUMBF-сегмента и по строке `trainedAlgorithmicMedia` в JSON exiftool; отдельного разбора `c2pa.actions`/CBOR нет, поэтому само значение `digitalSourceType` внутри C2PA видно только косвенно. `xmpMM:History` и `xmp:CreatorTool` не проверяются.
- `ingest` отсеивает доноров по EXIF `Software`, но **не** проверяет донорский XMP на `Iptc4xmpExt:DigitalSourceType`, `xmpMM:History`, `stEvt:softwareAgent`. Теоретически донор с XMP-следами генеративного редактирования (и без EXIF Software) может протащить сигнал в выход.
- `verify` не поддерживает WebP/MP4 (для не-JPEG/PNG — «unsupported file type»).
- ExifTool 12.76 не даёт именованного тега для `digitalSourceType` внутри C2PA actions — нужен разбор CBOR/JUMBF.

---

## 8. Что осталось непроверенным

1. **Help Center Meta** (правила «AI info», кнопка/процедура «Request review», сроки) — страницы за логином/JS, текст первоисточника не получен.
2. **Читает ли Meta «голый» XMP `DigitalSourceType` без C2PA** — заявление есть, изолирующего теста не нашёл.
3. **Читает ли Meta C2PA в PNG и MP4** — публичных тестов не нашёл.
4. **Момент чтения метаданных** и то, что остаётся в CDN-файле после загрузки, — не проверял.
5. **Reuters (55%)** — сам материал отдаёт 401; цифра взята из вторичных источников (The Verge, Cybernews, Gizmodo). Первичную методику не видел.
6. **Частоты FP/FN самой Meta** — не публикуются; все оценки косвенные.
7. **Есть ли у Meta развёрнутый общий классификатор** — публичных свидетельств нет; отсутствие меток в тестах Verge может объясняться и багом, и политикой.
8. **Поведение Instagram при загрузке PNG/HEIC/Reels/API** — не проверял.
9. **Использует ли Meta сторонних детекторов** (Hive/Reality Defender и т.п.) — подтверждений не нашёл.
10. **Актуальный статус Deepware и Deepfake-o-meter** — сайты/домены недоступны на момент среза.
11. **Точный текст FAQ `meta.ai/identification`** — получен только в пересказе Engadget; сама страница — JS-приложение.
12. **Юридическая квалификация** удаления меток в РФ/ЕС — не проверял; в отчёте только указание на существующие нормы.

---

## 9. Источники (с датами и статусом доступа)

**Meta / официальное**
- https://about.fb.com/news/2024/02/labeling-ai-generated-images-on-facebook-instagram-and-threads/ — 2024-02-06, доступно.
- https://about.fb.com/news/2024/04/metas-approach-to-labeling-ai-generated-content-and-manipulated-media/ — 2024-04-05, обновления 2024-07-01 и 2024-09-12, доступно.
- https://about.fb.com/news/2025/02/gen-ai-transparency-metas-ads-products/ — 2025-02-03, обновление 2026-06-01, доступно.
- https://about.fb.com/news/2026/07/meta-is-signing-the-eu-ai-act-code-of-practice-on-transparency-of-ai-generated-content/ — 2026-07-28, доступно.
- https://ai.meta.com/blog/introducing-muse-image-muse-video-msl/ — 2026-07-07, доступно.
- https://meta.ai/identification — доступно (UI; содержимое — JS).
- https://www.linuxfoundation.org/press/meta-joins-the-c2pa-steering-committee — 2024-09-05, доступно.

**Oversight Board**
- https://www.oversightboard.com/decision/fb-46usuh23/ — 2026-03-10, доступно.
- https://www.oversightboard.com/decision/fb-92ioq88s/ — 2026-09-17, доступно.
- https://www.oversightboard.com/decision/ig-4ueqal8u/ — кейс про AI-сексуализированное видео, доступно.

**Спецификации**
- https://c2pa.org/specifications/specifications/2.2/specs/C2PA_Specification.html — C2PA 2.2; §18.14.4.5, §15.10, Appendix A.5, доступно.
- https://cv.iptc.org/newscodes/digitalsourcetype/ — IPTC Digital Source Type, доступно.
- https://iptc.org/std/photometadata/specification/IPTC-PhotoMetadata — `Iptc4xmpExt:DigitalSourceType`, доступно.
- https://digital-strategy.ec.europa.eu/en/policies/code-practice-ai-generated-content — Article 50, 2026-08-02; PDF кодекса доступен.

**Пресса и независимые тесты**
- https://petapixel.com/2024/06/25/this-is-what-makes-instagram-flag-your-photo-as-made-with-ai/ — 2024-06-25, Cloudflare; читано через r.jina.ai.
- https://petapixel.com/2024/09/13/instagram-is-changing-how-it-labels-ai-content-again/ — 2024-09-13, читано через r.jina.ai.
- https://www.theverge.com/tech/968680/meta-ai-detection-labeling-content-seal-watermarks-synthid — 2026-07-22, доступно.
- https://www.theverge.com/ai-artificial-intelligence/989617/instagram-ai-content-label-confusion — 2026-09-04, доступно.
- https://www.engadget.com/2210223/meta-built-an-ai-detection-tool-to-id-images-and-video-created-with-its-new-models/ — 2026-07-07, доступно.
- https://www.engadget.com/2260894/oversight-board-says-metas-rules-ai-deepfakes-fundamentally-inadequate/ — 2026-09-17, доступно.
- https://restofworld.org/2026/meta-oversight-board-israel-iran-ai-disinformation/ — 2026-03-10, доступно.
- https://indicator.media/p/tech-platforms-fail-to-label-ai-content-c2pa-metadata — 2025-10-23, частично paywall.
- https://www.medianama.com/2025/11/223-audit-social-media-google-meta-ai-labelling/ — 2025-11-04, доступно.
- https://www.reuters.com/business/meta-ai-image-detector-fails-identify-some-its-own-cropped-ai-images-reuters-2026-07-10/ — 2026-07-10, **401**; цифры из вторичных источников.

**arXiv / исследования**
- 2604.24890 — C2PA security analysis, 2026-04-27.
- 2405.07145 — Stable Signature is Unstable, 2024-05-12.
- 2406.19435 — Chameleon/AIDE, 2024-06-27.
- 2510.09263 — SynthID-Image, 2025-10-10.
- 2608.03096 — FakeI2V-Bench, 2026-08-04.
- 2603.14658 — Human-AI ensembles, 2026-03-15.
- 2604.15027 — QuAD, 2026-04-16.
- 2610.04151 — Watermark/fingerprint soft-binding benchmark, 2026-10-02.
- 2412.09492 — Video Seal, 2024-12-12.
- 2410.05470 — Controllable regeneration watermark removal, 2024-10-07.
- 2511.19180 — Source camera identification (PRNU/JPEG/CNN), 2025-11-24.
- 2502.04901 — On the difficulty of robust publicly-detectable watermarks, 2025-02-07.

**Сервисы**
- https://hivemoderation.com/ai-generated-content-detection (теперь «Hive is now Deploy»).
- https://realitydefender.com/ — RealAPI, Gartner Market Shaper 2026-06-25.
- https://sensity.ai/ — API/on-prem.
- https://www.truemedia.org/ и https://www.truemedia.org/tools/our-models — Georgetown, EFFORT/MoE.
- https://www.getrealsecurity.com/ (упомянут в Indicator) — не проверял детально.
