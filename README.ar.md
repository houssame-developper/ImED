# ImED — نموذج أولي لتحرير الصور

**العربية** · [English](README.md)

نموذج أولي تعليمي لخدمة تحرير صور مؤقتة. يسجّل المستخدمون حساباتهم، ويرفعون الصور، وينفّذون
عمليات التحرير في الخلفية باستخدام Celery، ويشفّرون الصور المخزّنة، ويشاركونها مع حسابات أخرى،
ويصدّرون ملفات مشفّرة يستطيع مستخدم آخر في ImED فتحها.

---

## نظرة عامة

يعرض ImED واجهة خلفية غير متزامنة صغيرة لكنها متكاملة:

- **الحسابات** — التسجيل وتسجيل الدخول ورموز JWT (الوصول والتحديث) وتسجيل الخروج وإدارة الملف
  الشخصي.
- **الرفع** — رفع صور مُتحقَّق منها (النوع والحجم وعدد البكسلات) وتخزينها في MongoDB GridFS.
- **التحويلات** — تغيير الحجم والقص والتدوير والتصفية والمصغّرات، ينفّذها عامل Celery كي تبقى
  طلبات HTTP سريعة.
- **التشفير** — تشفير البايتات المخزّنة بخوارزمية AES-256-GCM، مع بقاء الصورة الأصلية متاحة
  للمستخدمين المصرّح لهم عبر نقطة فك التشفير عند القراءة.
- **تبادل الملفات المشفّرة** — تنزيل النص المشفّر الخام بامتداد `<name>.enc`، ويفتحه مستخدم آخر
  مسجّل الدخول من الواجهة لاستعادة الصورة.
- **المشاركة** — يمنح المالك صلاحية الوصول لمستخدمين آخرين لمدة محدودة ويسحبها عند الحاجة.
- **الاحتفاظ** — تنتهي صلاحية كل صورة بعد يومين من رفعها، ويحذفها مهمة تنظيف تعمل كل ساعة.
- **الحماية** — تحديد معدل الطلبات لكل مسار عبر Redis، وحدود حجم الطلب، وسياسة CORS.

### بنية المشروع

```text
.
├── app/
│   ├── main.py                 # تطبيق FastAPI ومسار إعدادات الواجهة وتثبيت الملفات الثابتة
│   ├── api/                    # مسارات المصادقة والمستخدمين والصور
│   ├── config/                 # الإعدادات وتهيئة Celery
│   ├── depends/                # تبعيات المصادقة وقاعدة البيانات
│   ├── middleware/             # وسيط حد حجم الطلب ووسيط تحديد المعدل
│   ├── repo/                   # مستودعات MongoDB / GridFS
│   ├── schemas/                # نماذج Pydantic للطلبات والاستجابات
│   ├── service/                # منطق المصادقة والمستخدمين والصور والتشفير
│   ├── tasks/                  # مهام Celery (التحويل والتنظيف)
│   ├── utils/                  # أدوات الصور والتشفير وكلمات المرور والرموز
│   └── static/                 # واجهة Tailwind متعددة الصفحات + وحدات ES
├── tests/                      # اختبارات الوحدة والتكامل
├── docker-compose.yml          # api و worker و beat و mongo و redis
├── Dockerfile
├── pyproject.toml
└── .env.example
```

---

## البنية وسير العمل

### 1. بنية النظام

```mermaid
flowchart LR
    subgraph Client["المتصفح — واجهة متعددة الصفحات على /ui"]
        UI["صفحات HTML + وحدات ES<br/>Tailwind CSS"]
    end

    subgraph API["واجهة FastAPI — المنفذ 8000"]
        MW["الوسائط البرمجية<br/>حد حجم الطلب · تحديد المعدل · CORS"]
        Routes["المسارات<br/>/auth · /users · /images"]
        Services["الخدمات<br/>المصادقة · الصور · التشفير"]
    end

    subgraph Storage["مخازن البيانات"]
        Mongo[("MongoDB<br/>المستخدمون + البيانات الوصفية للصور")]
        GridFS[("GridFS<br/>بايتات الصور")]
    end

    subgraph Background["المعالجة الخلفية"]
        Worker["عامل Celery<br/>images.transform<br/>images.purge_expired"]
        Beat["Celery beat<br/>جدولة كل ساعة"]
    end

    Redis[("Redis<br/>DB 0 الوسيط · DB 2 تحديد المعدل<br/>DB 3 حالة المصادقة")]

    UI -->|"HTTP JSON / multipart"| MW
    MW --> Routes
    Routes --> Services
    Services -->|"البيانات الوصفية"| Mongo
    Services -->|"البايتات"| GridFS
    Services -->|"العدادات / حالة الرموز"| Redis
    Routes -->|"task.delay()"| Redis
    Beat -->|"جدولة التنظيف"| Redis
    Redis -->|"رسائل المهام"| Worker
    Worker -->|"قراءة / تحديث"| Mongo
    Worker -->|"قراءة / تحديث"| GridFS
```

**خطوة بخطوة:**

1. **الواجهة** — يحمّل المتصفح صفحات HTML ووحدات ES من المسار `/ui`. لا حاجة إلى خطوة بناء؛ إذ
   تأتي Tailwind من شبكة CDN ويُحقن بادئة API عبر الملف `/ui/config.js`.
2. **الوسائط البرمجية** — يمر كل طلب عبر حارس حجم الطلب ومحدّد المعدل المعتمد على Redis (لمسارات
   API فقط) وسياسة CORS قبل أن يصل إلى المسار المناسب.
3. **المسارات** — تتحقق مسارات `/auth` و`/users` و`/images` من المدخلات بنماذج Pydantic وتفوّض
   العمل إلى الخدمات؛ ولا تحتوي على منطق قاعدة البيانات بنفسها.
4. **الخدمات** — تفرض قواعد الملكية وانتهاء الصلاحية والمشاركة، ثم تستدعي المستودعات.
5. **MongoDB** تخزّن حسابات المستخدمين والبيانات الوصفية للصور (`owner_id` و`file_id` والأبعاد
   والحالة و`encrypted` و`expires_at`).
6. **GridFS** يخزّن البايتات الفعلية سواء كانت غير مشفّرة أو مشفّرة بـ AES-GCM.
7. **Redis DB 0** هو وسيط Celery؛ تنشر فيه الواجهة المهام ويستهلكها العامل.
8. **Redis DB 2** يحفظ عدّادات تحديد المعدل ذات النافذة الثابتة؛ و**DB 3** يحفظ حالة المصادقة.
9. **عامل Celery** ينفّذ التحويلات ومهمة التنظيف في عملية منفصلة.
10. **Celery beat** ينشر جدول `images.purge_expired` كل ساعة.

### 2. سير عمل الرفع والتحويل

```mermaid
sequenceDiagram
    autonumber
    participant B as متصفح المستخدم
    participant A as واجهة FastAPI
    participant R as Redis (الوسيط)
    participant W as عامل Celery
    participant M as MongoDB / GridFS

    B->>A: POST /images/upload (multipart)
    A->>A: التحقق من النوع والحجم وعدد البكسلات
    A->>M: تخزين البايتات في GridFS + البيانات الوصفية (status pending)
    A-->>B: 201 ImageResponse

    B->>A: POST /images/{id}/transform (النوع + المعاملات)
    A->>A: التحقق من صلاحية الوصول ومن جسم الطلب
    A->>R: نشر images.transform.delay(id, payload)
    A-->>B: 202 ImageProcessStatus (queued, 0%)

    par العامل يلتقط المهمة
        R->>W: تسليم المهمة
        W->>M: ضبط الحالة processing
        W->>M: قراءة البايتات المخزّنة
        W->>W: فك التشفير إذا كانت الصورة مشفّرة
        W->>W: تطبيق التحويل باستخدام Pillow
        W->>W: إعادة التشفير إذا كانت مشفّرة
        W->>M: استبدال البايتات في المكان نفسه
        W->>M: ضبط الحالة processed (أو failed + error)
    and المتصفح يستطلع التقدّم
        loop كل 700 مللي ثانية تقريبًا حتى processed / failed
            B->>A: GET /images/{id}
            A-->>B: الحالة الحالية
        end
    end

    B->>A: GET /images/{id}/content (أو POST /decrypt)
    A-->>B: بايتات الصورة المحدّثة
    B->>B: تحديث المعاينة وإظهار الأبعاد الجديدة
```

**خطوة بخطوة:**

1. **الرفع** — ترسل الواجهة ملفًا متعدد الأجزاء؛ تتحقق الخدمة من نوع MIME وحجم البايتات وعدد
   البكسلات، ثم تكتب البايتات في GridFS.
2. **البيانات الوصفية** — تُنشأ وثيقة بحالة `status="pending"` و`encrypted=false` و
   `expires_at = وقت الرفع + يومان`.
3. **الطابور** — يتحقق المسار `POST /images/{id}/transform` من صلاحية الوصول أولًا (المعرّف غير
   الموجود يعيد 404، وغير المصرّح له 403، والمنتهي 410) ثم ينشر حمولة JSON قابلة للتسلسل إلى Redis.
4. **الاستجابة الفورية** — يعيد المسار `202 Accepted` مع `status="queued"` و`progress=0.0`؛ ولا
   ينتظر العامل.
5. **العامل** — يستهلك الرسالة ويضبط الوثيقة على `processing`، ثم يقرأ البايتات ويفك تشفيرها عند
   الحاجة ويطبّق التعديل المطلوب ويعيد التشفير إذا لزم، ثم يستبدل محتوى GridFS تحت المعرّف نفسه.
6. **الاكتمال** — تصبح الوثيقة `processed`، أو `failed` مع نص `error`.
7. **الاستطلاع** — تطلب صفحة التفاصيل البيانات الوصفية كل 700 مللي ثانية تقريبًا وتتوقف عند
   `processed` أو `failed`، ثم تعيد تحميل المعاينة. ولأن معرّف الملف لا يتغير، تُستخدم
   `cache: "no-store"` كي لا يعيد المتصفح استخدام البايتات القديمة.
8. **النتيجة** — تعرض الواجهة الأبعاد الفعلية بعد فك الترميز، أو توضّح أن تغيير الحجم لم يغيّر
   شيئًا لأن الصورة كانت تناسب الأبعاد المطلوبة أصلًا.

### 3. التشفير وتبادل الملفات المشفّرة

```mermaid
sequenceDiagram
    autonumber
    participant O as المالك (المتصفح)
    participant A as واجهة FastAPI
    participant M as MongoDB / GridFS
    participant F as المستلم (المتصفح)

    O->>A: POST /images/{id}/encrypt
    A->>A: تشفير AES-256-GCM (nonce + ciphertext)
    A->>M: استبدال البايتات وضبط encrypted = true
    A-->>O: 200 ImageResponse (encrypted: true)

    O->>A: GET /images/{id}/encrypted
    A->>M: قراءة النص المشفّر المخزّن
    A-->>O: <name>.enc (application/octet-stream)

    Note over O,F: يُنقل ملف .enc خارج التطبيق (بريد إلكتروني، USB، محادثة)

    F->>A: POST /images/open-encrypted (ملف .enc متعدد الأجزاء)
    A->>A: فك التشفير بالمفتاح العام والتحقق من وسم GCM
    A->>A: اكتشاف صيغة الصورة من البايتات المفكوكة
    A-->>F: صورة مفكوكة التشفير (image/png أو image/jpeg …)
    Note over A,M: فك التشفير يتم في الذاكرة ولا يُخزَّن أي شيء
```

**خطوة بخطوة:**

1. **التشفير** — المالك وحده من يحق له التشفير. تقرأ الخدمة البايتات المخزّنة وتشفّرها بخوارزمية
   AES-256-GCM باستخدام مفتاح التطبيق وقيمة nonce جديدة بطول 12 بايت، ثم تكتب النتيجة في ملف
   GridFS نفسه.
2. **العلامة** — تُعلَّم وثيقة البيانات الوصفية بـ `encrypted=true`؛ فتنتقل المعاينات والتنزيلات
   إلى مسار فك التشفير عند القراءة.
3. **التصدير** — يعيد المسار `GET /images/{id}/encrypted` البيانات الخام (nonce + النص المشفّر)
   كمرفق باسم `<filename>.enc`. ويرفض هذا المسار الصور غير المشفّرة.
4. **النقل** — يغادر الملف التطبيق. وأي شخص يملك البايتات ولديه حساب في ImED يمكنه محاولة فتحه.
5. **الفتح** — يرفع المستلم ملف `.enc` إلى المسار `POST /images/open-encrypted` (أو يستخدم صفحة
   **فتح ملف مشفّر**). تفكّ الواجهة التشفير بمفتاح التطبيق العام، ويرفض التحقق بوسم GCM أي ملف
   معدَّل أو غير ذي صلة بالخطأ `400`.
6. **المعاينة** — يُعاد نوع MIME المكتشف مع البايتات المفكوكة، فيستطيع المتصفح معاينة الصورة
   وتنزيلها. ولا يُكتب شيء في MongoDB أو GridFS.

> **ملاحظة أمنية:** المفتاح مشترك على مستوى التطبيق كله، لذا يُعدّ ملف `.enc` نفسه هو السر. يكفي
> امتلاك الملف لفتحه؛ فهذه مشاركة قائمة على الملف وليست إدارة مفاتيح لكل مستلم.

### 4. دورة حياة الصورة والاحتفاظ بها

```mermaid
flowchart TD
    Up["المستخدم يرفع صورة"] --> Check{"النوع والحجم<br/>وعدد البكسلات صالحة؟"}
    Check -->|"لا"| Reject["خطأ 422 / 413<br/>لا يُخزَّن شيء"]
    Check -->|"نعم"| Store["بايتات GridFS + البيانات الوصفية<br/>status: pending<br/>expires_at = الآن + يومان"]

    Store --> Transform["POST /images/{id}/transform"]
    Transform --> Queue["المهمة في طابور Redis"]
    Queue --> Work["العامل يضبط الحالة: processing"]
    Work --> Result{"هل نجح<br/>التحويل؟"}
    Result -->|"نعم"| Done["status: processed<br/>استبدال البايتات في المكان نفسه"]
    Result -->|"لا"| Failed["status: failed<br/>تسجيل الخطأ"]

    Done --> Access["المالك أو مستخدم مُشارَك<br/>معاينة / تنزيل / تشفير"]
    Failed --> Access

    Access --> Delete{"هل يحذف المالك<br/>الصورة؟"}
    Delete -->|"نعم"| Removed["204 No Content<br/>حذف البيانات الوصفية وبايتات GridFS"]
    Delete -->|"لا"| Expiry{"هل حان<br/>expires_at؟"}
    Expiry -->|"لا"| Access
    Expiry -->|"نعم"| Purge["مهمة beat كل ساعة<br/>images.purge_expired<br/>تحذف البيانات الوصفية والبايتات"]
```

**خطوة بخطوة:**

1. **التحقق** — تُرفض أنواع MIME غير المدعومة والملفات الأكبر من الحد والصور التي تتجاوز حد
   البكسلات قبل التخزين.
2. **التخزين** — تحصل الصور المقبولة على ملف في GridFS ووثيقة بيانات وصفية بتاريخ انتهاء بعد
   يومين.
3. **التحويل** — تنقل مهمة في الطابور الوثيقة من `processing` إلى `processed` أو `failed`.
4. **الوصول** — يستطيع المالك والمستخدمون المشاركون صراحةً القراءة والتحويل والتشفير والتنزيل؛
   أما الحذف والتشفير وإدارة المشاركة فمحصورة بالمالك.
5. **الحذف اليدوي** — يحذف المالك البيانات الوصفية وبايتات GridFS معًا (`204`).
6. **الانتهاء التلقائي** — يشغّل Celery beat المهمة `images.purge_expired` في بداية كل ساعة،
   فتحذف أي وثيقة تجاوزت `expires_at` مع بايتاتها.
7. **الوصول بعد الانتهاء** — تُخفى الصور المنتهية من القوائم وتُرفض بالخطأ `410 Gone`.

---

## التقنيات المستخدمة

| الطبقة | التقنية | الدور |
|---|---|---|
| الواجهة الخلفية | FastAPI 0.162، Uvicorn 0.54 | توجيه HTTP والتحقق من المدخلات وتوثيق OpenAPI |
| النماذج | Pydantic 2.14، pydantic-settings | مخططات الطلبات والاستجابات وإعدادات `.env` |
| قاعدة البيانات | MongoDB 7، Motor 3.7، PyMongo 4.19 | وثائق البيانات الوصفية وتخزين البايتات في GridFS |
| الطابور | Celery 5.7، Redis 7 | التحويلات الخلفية ومهمة التنظيف المجدولة |
| معالجة الصور | Pillow 13 | تغيير الحجم والقص والتدوير والتصفية والمصغّرات |
| الأمان | PyJWT 2.10، cryptography 50 | مصادقة JWT وكلمات مرور scrypt وAES-256-GCM وHMAC |
| الواجهة الأمامية | HTML، Tailwind CSS (CDN)، وحدات ES | واجهة متعددة الصفحات تُقدَّم من `/ui` |
| الأدوات | uv، pytest 8.4، ruff 0.12، Docker Compose | البيئة والاختبارات والفحص والتشغيل المحلي |

---

## المتطلبات المسبقة

- **Docker** و**Docker Compose** (الطريقة الموصى بها).
- **Python 3.12** و**uv** لسير العمل المحلي والاختبارات.
- منافذ متاحة: **8000** (الواجهة/API)، **27017** (MongoDB)، **6379** (Redis).
- متصفح حديث يدعم وحدات ES.

---

## التثبيت والإعداد

### 1. إنشاء ملف البيئة

```bash
cp .env.example .env
```

ولّد المفاتيح السرية (نفّذ الأمر لكل قيمة):

```bash
python -c "import os,base64;print(base64.b64encode(os.urandom(32)).decode())"
```

ضع النتائج في ملف `.env`:

```dotenv
JWT_SECRET_KEY=<random string>
ENCRYPTION_KEY=<base64 32-byte key>
SIGNING_KEY=<base64 32-byte key>
```

يُشترط وجود `ENCRYPTION_KEY` للتشفير وفك التشفير عند القراءة وفتح ملفات `.enc`. لا ترفع ملف
`.env` إلى المستودع أبدًا؛ فملف `.gitignore` يستثنيه أصلًا.

### 2. تشغيل المنظومة كاملة باستخدام Docker (موصى به)

```bash
docker compose up -d --build
docker compose ps
```

يشغّل هذا الأمر خمس خدمات:

| الخدمة | الأمر | الغرض |
|---|---|---|
| `api` | `uvicorn app.main:app` | واجهة HTTP والملفات الثابتة للواجهة |
| `worker` | `celery -A app.config.celery worker` | مهام التحويل والتنظيف |
| `beat` | `celery -A app.config.celery beat` | جدول التنظيف كل ساعة |
| `mongo` | `mongo:7` | البيانات الوصفية + GridFS |
| `redis` | `redis:7-alpine` | الوسيط وتحديد المعدل وحالة المصادقة |

تستبدل Compose عناوين الاتصال كي تتواصل الحاويات عبر شبكة Compose
(`mongodb://mongo:27017` و`redis://redis:6379/...`).

افتح:

- الواجهة: <http://localhost:8000/ui/>
- توثيق API التفاعلي: <http://localhost:8000/docs>

> ملفات الواجهة الثابتة تُضمَّن داخل صورة Docker. بعد تعديل ملفات HTML/JS، أعد بناء خدمة API:
> `docker compose up -d --build api`.

### 3. التشغيل المحلي (اختياري)

```bash
uv venv
source .venv/bin/activate
uv pip install -e ".[dev]"
uvicorn app.main:app --reload
```

يجب أن يكون MongoDB وRedis يعملان. وفي نوافذ طرفية منفصلة:

```bash
celery -A app.config.celery worker --loglevel=INFO
celery -A app.config.celery beat --loglevel=INFO --schedule=/tmp/celerybeat-schedule
```

---

## الاستخدام

### واجهة الويب

| الصفحة | الغرض |
|---|---|
| `login.html` / `register.html` | تسجيل الدخول أو إنشاء حساب (كلمة المرور ≥ 8 أحرف) |
| `upload.html` | اختيار صورة أو سحبها ثم رفعها |
| `images.html` | معرض الصور المملوكة والمُشاركة مع شارات الحالة والتشفير |
| `image.html` | التفاصيل: المعاينة والبيانات الوصفية والتنزيل والتشفير والتحويل والمشاركة وسحبها والحذف |
| `open.html` | فتح ملف `.enc` مستلم ومعاينة الصورة المفكوكة وتنزيلها |

في صفحة التفاصيل:

- **التحويل** — اختر النوع واملأ الحقول التي تظهر تلقائيًا:

  | النوع | المعاملات |
  |---|---|
  | `resize` | `width` و`height` (ملاءمة داخل الصندوق مع الحفاظ على النسبة) |
  | `crop` | `width` و`height` و`x` و`y` اختياريًا (التمركز عند إغفالهما) |
  | `rotate` | `angle` بالدرجات (عكس عقارب الساعة مع توسيع اللوحة) |
  | `filter` | `name` و`radius` اختياريًا للتمويه الغاوسي |
  | `thumbnail` | `size` (الضلع الأطول، ولا يكبير الصورة أبدًا) |

  عوامل التصفية المدعومة: `BLUR` و`EMBOSS` و`SMOOTH` و`GAUSSIAN_BLUR` و`GRAYSCALE`.

- **التشفير** — يشفّر البايتات المخزّنة؛ وتبقى المعاينة ظاهرة لأن ImED يفكّ التشفير للعرض فقط.
  ثم تعرض الصفحة زرّي **تنزيل مفكوك** و**تنزيل مشفّر**.
- **المشاركة** — الصق معرّف المستخدم المستلم؛ ويمكن أن تنتهي الصلاحية بعد عدد من الساعات.
- **الحذف** — يحذف البيانات الوصفية والبايتات نهائيًا.

### مرجع سريع لواجهة API

كل المسارات تحت `/api/v1`، والمسارات المحمية تحتاج إلى
`Authorization: Bearer <access_token>`.

| الطريقة | المسار | الوصول | الغرض |
|---|---|---|---|
| POST | `/auth/register` | عام | إنشاء حساب وإرجاع الرموز |
| POST | `/auth/login` | عام | تبديل بيانات الدخول برموز |
| POST | `/auth/refresh` | عام | إصدار رمز وصول جديد |
| POST | `/auth/logout` | bearer | إبطال الجلسة الحالية |
| GET | `/users/me` | bearer | الملف الشخصي الحالي |
| PUT | `/users/me` | bearer | تحديث الحساب |
| DELETE | `/users/me` | bearer | حذف الحساب |
| POST | `/images/upload` | bearer | رفع صورة متعددة الأجزاء |
| GET | `/images` | bearer | قائمة الصور المملوكة والمُشاركة |
| POST | `/images/open-encrypted` | bearer | فك تشفير ملف `.enc` مرفوع |
| GET | `/images/{id}` | bearer | البيانات الوصفية والحالة الحالية |
| GET | `/images/{id}/content` | bearer | البايتات المخزّنة |
| GET | `/images/{id}/encrypted` | bearer | النص المشفّر باسم `<name>.enc` |
| POST | `/images/{id}/share` | المالك | منح الوصول (مع انتهاء صلاحية اختياري) |
| DELETE | `/images/{id}/share/{user_id}` | المالك | سحب الوصول |
| POST | `/images/{id}/encrypt` | المالك | تشفير البايتات المخزّنة |
| POST | `/images/{id}/decrypt` | bearer | البايتات مفكوكة التشفير |
| POST | `/images/{id}/transform` | bearer | وضع تحويل في الطابور (`202`) |
| DELETE | `/images/{id}` | المالك | حذف الصورة وبايتاتها |

### جولة باستخدام curl

```bash
# 1. التسجيل (أو تسجيل الدخول) والاحتفاظ برمز الوصول
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email":"demo@example.com","password":"Password123!"}' | jq -r .access_token)

# 2. الرفع
ID=$(curl -s -X POST http://localhost:8000/api/v1/images/upload \
  -H "Authorization: Bearer $TOKEN" \
  -F file=@photo.png | jq -r .id)

# 3. وضع تحويل تغيير الحجم في الطابور والاستطلاع حتى الانتهاء
curl -s -X POST http://localhost:8000/api/v1/images/$ID/transform \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"transformation_type":"resize","parameters":{"width":400,"height":300}}'
curl -s http://localhost:8000/api/v1/images/$ID -H "Authorization: Bearer $TOKEN"

# 4. التشفير ثم تصدير النص المشفّر
curl -s -X POST http://localhost:8000/api/v1/images/$ID/encrypt \
  -H "Authorization: Bearer $TOKEN"
curl -s http://localhost:8000/api/v1/images/$ID/encrypted \
  -H "Authorization: Bearer $TOKEN" -o photo.png.enc

# 5. فتح ملف .enc بمستخدم آخر مسجّل الدخول
curl -s -X POST http://localhost:8000/api/v1/images/open-encrypted \
  -H "Authorization: Bearer $OTHER_TOKEN" \
  -F file=@photo.png.enc -o restored.png
```

### الاختبارات والفحص

```bash
uv run pytest
uv run ruff check .
```

### ملاحظات حول السلوك

- تنتهي صلاحية الصور بعد **يومين** من رفعها؛ ويحذف التنظيف الذي يعمل كل ساعة البيانات الوصفية
  والبايتات معًا.
- تُسجَّل الحقول `width` و`height` و`size_bytes` في البيانات الوصفية عند الرفع ولا تُعاد حوسبتها
  بعد التحويل؛ وتعرض صفحة التفاصيل الأبعاد الفعلية بعد فك الترميز في رسالة النتيجة والمعاينة.
- يستخدم التحويل صلاحية القراءة العادية، لذا يمكن للمستخدم المُشارَك معه تحويل الصورة أيضًا؛ أما
  التشفير والحذف وإدارة المشاركة فمحصورة بالمالك.
