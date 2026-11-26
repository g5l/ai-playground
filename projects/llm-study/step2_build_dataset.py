"""Step 2 — build the training and validation data.

Run:  python step2_build_dataset.py
Writes train.jsonl and val.jsonl in the chat "messages" format, prints statistics
and 20 random examples to spot-check by hand.
Done when: the 20 examples all have correct labels and the stats look balanced.

How the data is made
--------------------
Every review is assembled from small labeled phrases ("clauses"). A complaint clause
carries exactly one issue category; a praise clause carries none. Because the label is
computed from the clauses that went in, every label is correct by construction. Hand
labeling 800 reviews would be slow and inconsistent, and labels from another LLM would
copy that model's mistakes.

The labeling conventions match the test set:
  positive = only praise, no complaints        -> issues []
  negative = only complaints                   -> issues = the complaint categories
  mixed    = at least one praise AND one complaint
  Positive remarks about an aspect ("arrived early", "battery lasts days") are NOT issues.
  "product" = the product name exactly as written in the review, lowercase.

The weakness of template data is that the model can learn the templates instead of the
task. We fight that with many phrasings per category, random clause order, different
connectors and noise (lowercase text, missing punctuation). Step 7 tells us if it worked,
because the test reviews were written by hand and share no sentences with this data.
"""
import json
import random
import re
from collections import Counter
from difflib import SequenceMatcher

from common import ISSUE_CATEGORIES, SYSTEM_PROMPT, load_jsonl

SEED = 42
N_EXAMPLES = 800
VAL_FRACTION = 0.1
rng = random.Random(SEED)   # fixed seed: running the script twice gives the same data

# ---------------------------------------------------------------------------
# Products. "kind" decides which issues make sense: a hoodie has no battery,
# a frying pan has no "performance", only clothing has size problems.
# ---------------------------------------------------------------------------
KIND_ISSUES = {
    "electronic": ["price", "quality", "delivery", "battery", "customer_service", "performance", "packaging"],
    "appliance":  ["price", "quality", "delivery", "customer_service", "performance", "packaging"],
    "clothing":   ["price", "quality", "delivery", "size_fit", "customer_service", "packaging"],
    "general":    ["price", "quality", "delivery", "customer_service", "packaging"],
}

# English: (name, is_plural, kind). Plural matters for grammar: "it is" vs "they are".
PRODUCTS_EN = [
    ("bluetooth speaker", False, "electronic"), ("headphones", True, "electronic"),
    ("power bank", False, "electronic"), ("smartphone", False, "electronic"),
    ("electric scooter", False, "electronic"), ("action camera", False, "electronic"),
    ("fitness tracker", False, "electronic"), ("cordless drill", False, "electronic"),
    ("game controller", False, "electronic"), ("noise cancelling earbuds", True, "electronic"),
    ("webcam", False, "electronic"), ("electric shaver", False, "electronic"),
    ("hair dryer", False, "appliance"), ("microwave", False, "appliance"),
    ("coffee maker", False, "appliance"), ("toaster", False, "appliance"),
    ("air purifier", False, "appliance"), ("food processor", False, "appliance"),
    ("stand mixer", False, "appliance"), ("dishwasher", False, "appliance"),
    ("sneakers", True, "clothing"), ("hoodie", False, "clothing"), ("t-shirt", False, "clothing"),
    ("winter coat", False, "clothing"), ("boots", True, "clothing"), ("leggings", True, "clothing"),
    ("rain jacket", False, "clothing"), ("swimsuit", False, "clothing"),
    ("yoga mat", False, "general"), ("frying pan", False, "general"), ("water bottle", False, "general"),
    ("suitcase", False, "general"), ("office desk", False, "general"), ("sunglasses", True, "general"),
    ("wallet", False, "general"), ("face cream", False, "general"), ("umbrella", False, "general"),
    ("knife set", False, "general"), ("pillow", False, "general"), ("board game", False, "general"),
]

# Portuguese: (name, gender, kind). Gender drives agreement: "o moletom é caro" / "a bota é cara".
PRODUCTS_PT = [
    ("caixa de som", "f", "electronic"), ("fone bluetooth", "m", "electronic"),
    ("smartphone", "m", "electronic"), ("relógio inteligente", "m", "electronic"),
    ("teclado sem fio", "m", "electronic"), ("câmera", "f", "electronic"),
    ("patinete elétrico", "m", "electronic"), ("headset", "m", "electronic"),
    ("power bank", "m", "electronic"), ("caixinha de som", "f", "electronic"),
    ("barbeador elétrico", "m", "electronic"), ("controle de videogame", "m", "electronic"),
    ("aspirador de pó", "m", "appliance"), ("micro-ondas", "m", "appliance"),
    ("ventilador", "m", "appliance"), ("secador de cabelo", "m", "appliance"),
    ("torradeira", "f", "appliance"), ("batedeira", "f", "appliance"),
    ("máquina de lavar", "f", "appliance"), ("sanduicheira", "f", "appliance"),
    ("camiseta", "f", "clothing"), ("moletom", "m", "clothing"), ("bermuda", "f", "clothing"),
    ("sandália", "f", "clothing"), ("bota", "f", "clothing"), ("vestido", "m", "clothing"),
    ("camisa social", "f", "clothing"), ("legging", "f", "clothing"),
    ("frigideira", "f", "general"), ("garrafa térmica", "f", "general"), ("mala de viagem", "f", "general"),
    ("travesseiro", "m", "general"), ("colchão", "m", "general"), ("carteira", "f", "general"),
    ("protetor solar", "m", "general"), ("luminária", "f", "general"), ("estante", "f", "general"),
    ("jogo de panelas", "m", "general"), ("guarda-chuva", "m", "general"), ("tapete", "m", "general"),
]

# ---------------------------------------------------------------------------
# Phrase banks. Placeholders:
#   {S} subject that refers to the product, {O} object that refers to the product.
#       The first clause that mentions the product gets the full name ("the hoodie");
#       later ones get a pronoun ("it"/"they" in English, dropped in Portuguese).
#   English agreement: {be} is/are, {was} was/were, {has} has/have, {s} "s" or "".
#   Portuguese agreement: {a} o/a ending (car{a} -> caro/cara).
# A clause is either a string (fits every product) or (string, {kinds}) to restrict it.
# ---------------------------------------------------------------------------
EL, AP, CL = "electronic", "appliance", "clothing"

COMPLAINTS = {"en": {
    "price": [
        "{S} {be} way too expensive", "it's overpriced for what you get", "the price is ridiculous",
        "{S} cost way too much", "not worth the money at all", "the price went up a lot since my last order",
        "you can find better for half the price", "I paid far too much for {O}",
    ],
    "quality": [
        "{S} broke after two weeks", "{S} started falling apart within a month",
        "the material feels cheap and flimsy", ("{S} stopped working after a few days", {EL, AP}),
        "a piece snapped off on day one", "{S} {was} already worn out after a month",
        "the finish peeled off quickly", "{S} came with a defect",
        ("the stitching came loose after the first wash", {CL}),
        ("the handle came loose almost immediately", {AP, "general"}),
    ],
    "delivery": [
        "shipping took almost a month", "the order arrived two weeks late", "delivery was delayed three times",
        "it took forever to arrive", "the courier lost my package for ten days",
        "it was supposed to arrive in 3 days and took 3 weeks", "the tracking said delivered but it showed up a week later",
    ],
    "battery": [
        "the battery dies in a couple of hours", "the battery barely lasts half a day",
        "the battery won't hold a charge anymore", "charging takes forever and the battery drains fast",
        "battery life is terrible", "after a month the battery only lasts an hour",
        "the battery drains even when {S} {be} switched off",
    ],
    "size_fit": [
        "{S} {be} way too small, I had to size up", "{S} run{s} large", "the size chart is completely off",
        "{S} {was} too tight even in my usual size", "I ordered my usual size and {S} {was} huge",
        "I had to return {O} for a bigger size",
    ],
    "customer_service": [
        "customer support never replied to my emails", "the seller ignored my refund request",
        "support was rude and useless", "I waited two weeks for an answer from the seller",
        "nobody from customer service could help me", "the store refused to exchange {O}",
        "the warranty claim went nowhere because support stopped answering",
    ],
    "performance": [
        "{S} {be} painfully slow", "{S} keep{s} freezing", "{S} take{s} forever to do anything",
        "{S} {be} too weak to do the job", ("{S} keep{s} disconnecting", {EL}),
        ("the app lags constantly", {EL}), ("{S} {has} no power at all", {AP}),
        ("{S} take{s} ages to get going", {AP}),
    ],
    "packaging": [
        "the box arrived crushed", "{S} came in a torn bag with no protection", "the packaging was soaked",
        "the box was already open when it arrived", "there was no padding in the box",
        "the package was damaged and barely taped shut",
    ],
}, "pt": {
    "price": [
        "{S} é car{a} demais", "o preço é absurdo", "não vale o que custa", "o preço subiu muito e não compensa",
        "dá pra achar melhor pela metade do preço", "{S} custou uma fortuna", "paguei caro demais",
    ],
    "quality": [
        "{S} quebrou em duas semanas", ("{S} parou de funcionar depois de poucos dias", {EL, AP}),
        "o material é fraco e parece barato", "uma peça quebrou no primeiro dia",
        "{S} já está gast{a} depois de um mês", "a pintura descascou rápido", "{S} veio com defeito",
        ("a costura soltou depois da primeira lavagem", {CL}),
        ("o cabo soltou quase na hora", {AP, "general"}),
    ],
    "delivery": [
        "a entrega demorou quase um mês", "o pedido chegou duas semanas atrasado", "a entrega atrasou três vezes",
        "o prazo era de 3 dias e levou 3 semanas", "a transportadora perdeu meu pacote por dez dias",
        "demorou uma eternidade para chegar",
    ],
    "battery": [
        "a bateria acaba em duas horas", "a bateria não dura nem meio dia", "a bateria não segura carga",
        "a bateria descarrega sozinha", "a duração da bateria é péssima",
        "demora horas para carregar e descarrega rápido",
    ],
    "size_fit": [
        "{S} ficou pequen{a} demais, tive que trocar", "{S} ficou enorme, mesmo no meu tamanho de sempre",
        "a tabela de medidas está errada", "{S} veio apertad{a} demais",
        "tive que devolver para pegar um tamanho maior", "o tamanho não bate com a tabela",
    ],
    "customer_service": [
        "o suporte nunca respondeu meus e-mails", "o vendedor ignorou meu pedido de reembolso",
        "o atendimento foi péssimo", "esperei duas semanas por uma resposta do vendedor",
        "ninguém do SAC conseguiu me ajudar", "a loja se recusou a trocar",
        ("o técnico da assistência nunca apareceu", {EL, AP}),
    ],
    "performance": [
        "{S} é muito lent{a}", "{S} trava toda hora", "{S} demora uma eternidade para fazer qualquer coisa",
        "{S} é frac{a} demais para o serviço", ("{S} desconecta o tempo todo", {EL}),
        ("o aplicativo trava sem parar", {EL}), ("{S} não tem potência nenhuma", {AP}),
        ("{S} demora muito para dar conta do serviço", {AP}),
    ],
    "packaging": [
        "a caixa chegou amassada", "veio num saco rasgado, sem proteção nenhuma", "a embalagem chegou molhada",
        "a caixa estava aberta quando chegou", "não tinha nenhum plástico bolha na caixa",
        "a embalagem veio toda rasgada",
    ],
}}

# Praise about one aspect. These teach the model that mentioning "battery" or
# "delivery" is not the same as complaining about it.
ASPECT_PRAISE = {"en": {
    "price": ["great value for the price", "{S} {was} cheaper than in the store", "worth every penny"],
    "quality": ["{S} feel{s} really solid", "the build quality is excellent", "great materials"],
    "delivery": ["it arrived two days early", "shipping was super fast", "delivery was quick"],
    "battery": ["the battery lasts for days", "battery life is amazing", "{S} charge{s} really fast"],
    "size_fit": ["{S} fit{s} perfectly", "true to size", "the size chart was spot on"],
    "customer_service": ["the seller answered all my questions right away", "customer support was very helpful"],
    "performance": ["{S} {be} really fast", "{S} work{s} flawlessly", "{S} {has} plenty of power"],
    "packaging": ["it came perfectly packed", "the packaging was great", "everything was well protected in the box"],
}, "pt": {
    "price": ["o preço é ótimo", "{S} foi mais barat{a} que na loja", "vale cada centavo"],
    "quality": ["o acabamento é excelente", "{S} é muito resistente", "material de primeira"],
    "delivery": ["chegou antes do prazo", "a entrega foi super rápida", "entrega rápida"],
    "battery": ["a bateria dura dias", "a bateria é ótima", "carrega muito rápido"],
    "size_fit": ["{S} serviu perfeitamente", "o tamanho é exato", "a tabela de medidas está certinha"],
    "customer_service": ["o vendedor respondeu tudo na hora", "o atendimento foi excelente"],
    "performance": ["{S} é muito rápid{a}", "{S} funciona perfeitamente", "{S} é potente"],
    "packaging": ["veio super bem embalado", "a embalagem é caprichada", "chegou tudo bem protegido"],
}}

GENERAL_PRAISE = {
    "en": ["I love {O}", "{S} {be} excellent", "{S} look{s} great", "{S} {be} exactly what I needed",
           "{S} {be} beautiful", "really happy with {O}", ("{S} work{s} as described", {EL, AP})],
    "pt": ["amei {O}", "{S} é excelente", "{S} é lind{a}", "{S} é exatamente o que eu precisava",
           "{S} é ótim{a}", "recomendo {O}", ("{S} funciona como descrito", {EL, AP})],
}

CLOSERS = {
    "en": {"positive": ["Highly recommend!", "Would buy again.", "Five stars.", "Best purchase this year."],
           "negative": ["Very disappointed.", "Would not recommend.", "Avoid.", "Returning {O}."],
           "mixed": ["Overall it's okay.", "Three stars."]},
    "pt": {"positive": ["Recomendo!", "Compraria de novo.", "Nota 10.", "Melhor compra do ano."],
           "negative": ["Que decepção.", "Não recomendo.", "Não comprem.", "Vou devolver."],
           "mixed": ["No geral, é ok.", "Nota 3."]},
}

# Used only when no other clause names the product, so the review always contains it.
INTROS = {"en": ["Bought {O} a few weeks ago.", "I ordered {O} last month."],
          "pt": ["Comprei {O} mês passado.", "Pedi {O} faz umas semanas."]}

# How the praise group and the complaint group are joined in a mixed review.
CONTRAST = {
    "en": {"praise_first": [", but ", ". However, ", ". Unfortunately, "],
           "complaint_first": [". Still, ", ". On the bright side, ", ". Otherwise, ", ", but "]},
    "pt": {"praise_first": [", mas ", ", porém ", ". Pena que ", ". Só que "],
           "complaint_first": [". Pelo menos ", ". Tirando isso, ", ". Fora isso, ", ", mas "]},
}
AND = {"en": [", and ", ". ", ", "], "pt": [" e ", ". ", ", "]}


# ---------------------------------------------------------------------------
# Assembly
# ---------------------------------------------------------------------------
def pick(options, kind):
    """Pick a clause that fits this kind of product."""
    allowed = [c if isinstance(c, str) else c[0]
               for c in options if isinstance(c, str) or kind in c[1]]
    return rng.choice(allowed)


def fill(template, lang, product, is_anchor):
    """Fill placeholders. The anchor clause names the product; others use a pronoun."""
    name, extra, _ = product
    if lang == "en":
        plural = extra
        if is_anchor:
            ref = rng.choice(["the ", "these " if plural else "this ", "the ", "my "]) + name
            subj = obj = ref
        else:
            subj, obj = ("they", "them") if plural else ("it", "it")
        values = {"S": subj, "O": obj, "be": "are" if plural else "is", "was": "were" if plural else "was",
                  "has": "have" if plural else "has", "s": "" if plural else "s"}
    else:
        fem = extra == "f"
        if is_anchor:
            article = rng.choice([("a", "o"), ("esta", "este")])[0 if fem else 1]
            subj = obj = f"{article} {name}"
        else:
            subj = obj = ""   # Portuguese drops the pronoun: "quebrou em duas semanas"
        values = {"S": subj, "O": obj, "a": "a" if fem else "o"}
    text = template.format(**values)
    return " ".join(text.split())   # tidy spaces left by a dropped pronoun


def capitalize_sentences(text):
    return re.sub(r"(^|[.!?]\s+)([a-zà-ÿ])", lambda m: m.group(1) + m.group(2).upper(), text)


def join_group(clauses, lang):
    out = clauses[0]
    for c in clauses[1:]:
        out += rng.choice(AND[lang]) + c
    return out


# Battery, size and performance only fit some products, so with uniform sampling they
# would be rare. Up-weighting them keeps every category well represented.
ISSUE_WEIGHTS = {"battery": 3, "size_fit": 3, "performance": 1.5}


def weighted_sample(options, k):
    """Pick k distinct issues, favoring the rarer categories."""
    chosen, pool = [], list(options)
    for _ in range(k):
        c = rng.choices(pool, weights=[ISSUE_WEIGHTS.get(o, 1) for o in pool])[0]
        chosen.append(c)
        pool.remove(c)
    return chosen


def make_example(lang, sentiment):
    product = rng.choice(PRODUCTS_EN if lang == "en" else PRODUCTS_PT)
    kind = product[2]
    possible = KIND_ISSUES[kind]

    # 1. Decide the label first, then write text that matches it.
    if sentiment == "positive":
        issues = []
    else:
        k = rng.choices([1, 2, 3], weights=[55, 35, 10])[0]
        if sentiment == "mixed":
            k = min(k, 2)
        issues = weighted_sample(possible, k)

    n_praise = {"positive": rng.choice([1, 2, 2, 3]), "mixed": rng.choice([1, 1, 2]), "negative": 0}[sentiment]
    praise_aspects = [a for a in possible if a not in issues]  # never praise and criticize the same thing
    praise = []
    while len(praise) < n_praise:
        if rng.random() < 0.5:
            clause = pick(GENERAL_PRAISE[lang], kind)
        else:
            clause = pick(ASPECT_PRAISE[lang][rng.choice(praise_aspects)], kind)
        if clause not in praise:   # don't repeat the same phrase in one review
            praise.append(clause)
    complaints = [pick(COMPLAINTS[lang][issue], kind) for issue in issues]
    rng.shuffle(praise)
    rng.shuffle(complaints)

    # 2. Order the groups and fill placeholders. The first product mention gets the name.
    groups = [g for g in ([praise, complaints] if rng.random() < 0.6 else [complaints, praise]) if g]
    mentions = any("{S}" in c or "{O}" in c for g in groups for c in g)
    anchored = False
    filled_groups = []
    for g in groups:
        filled = []
        for c in g:
            is_anchor = not anchored and ("{S}" in c or "{O}" in c)
            anchored = anchored or is_anchor
            filled.append(fill(c, lang, product, is_anchor))
        filled_groups.append(filled)

    text = join_group(filled_groups[0], lang)
    if len(filled_groups) == 2:   # mixed: join praise and complaints with a contrast word
        key = "praise_first" if groups[0] is praise else "complaint_first"
        text += rng.choice(CONTRAST[lang][key]) + join_group(filled_groups[1], lang)
    text += "!" if sentiment == "positive" and rng.random() < 0.3 else "."

    if not mentions:
        text = fill(rng.choice(INTROS[lang]), lang, product, True) + " " + text
    if rng.random() < {"positive": 0.3, "negative": 0.3, "mixed": 0.1}[sentiment]:
        text += " " + fill(rng.choice(CLOSERS[lang][sentiment]), lang, product, False)

    # 3. Noise, so the model doesn't rely on perfectly clean input.
    text = capitalize_sentences(text)
    if rng.random() < 0.1:
        text = text.lower()
    if rng.random() < 0.15:
        text = text.rstrip(".!")

    # Issues in a fixed order: one canonical answer per input makes the target easier to learn.
    expected = {"product": product[0], "sentiment": sentiment,
                "issues": [c for c in ISSUE_CATEGORIES if c in issues]}
    return text, expected


def to_messages(text, expected):
    """The chat format used for training. The assistant turn is what the model learns to write."""
    return {"messages": [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": text},
        {"role": "assistant", "content": json.dumps(expected, ensure_ascii=False)},
    ]}


# ---------------------------------------------------------------------------
# Generate, check for test leakage, split, save
# ---------------------------------------------------------------------------
# Class balance: the baseline confused mixed with negative, so those two get the most examples.
SENTIMENT_WEIGHTS = {"positive": 0.3, "negative": 0.35, "mixed": 0.35}

test_texts = [ex["text"].lower() for ex in load_jsonl("test_set.jsonl")]
examples, seen = [], set()
dropped_similar = 0
max_similarity = 0.0

while len(examples) < N_EXAMPLES:
    lang = rng.choice(["en", "pt"])
    sentiment = rng.choices(list(SENTIMENT_WEIGHTS), weights=list(SENTIMENT_WEIGHTS.values()))[0]
    text, expected = make_example(lang, sentiment)
    if text.lower() in seen:
        continue   # duplicates would count twice in the loss and could end up in both train and val
    # Leakage guard: drop anything too close to a test review, so the test score stays honest.
    sim = max(SequenceMatcher(None, text.lower(), t).ratio() for t in test_texts)
    if sim > 0.7:
        dropped_similar += 1
        continue
    max_similarity = max(max_similarity, sim)
    seen.add(text.lower())
    examples.append((lang, text, expected))

# Validation set: examples the model never trains on. Its loss tells us if the model is
# learning the task in general or just memorizing the training examples (overfitting).
rng.shuffle(examples)
n_val = int(len(examples) * VAL_FRACTION)
splits = {"val": examples[:n_val], "train": examples[n_val:]}
for name, rows in splits.items():
    with open(f"{name}.jsonl", "w", encoding="utf-8") as f:
        for _, text, expected in rows:
            f.write(json.dumps(to_messages(text, expected), ensure_ascii=False) + "\n")

# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------
print(f"Wrote train.jsonl ({len(splits['train'])}) and val.jsonl ({len(splits['val'])})")
print(f"Leakage check: dropped {dropped_similar} too similar to test; "
      f"max similarity kept = {max_similarity:.2f} (1.0 = identical)")
for name, rows in splits.items():
    langs = Counter(lang for lang, _, _ in rows)
    sents = Counter(e["sentiment"] for _, _, e in rows)
    n_issues = Counter(len(e["issues"]) for _, _, e in rows)
    print(f"\n[{name}] languages {dict(langs)} | sentiment {dict(sents)} | issues per review {dict(sorted(n_issues.items()))}")
issue_counts = Counter(i for _, _, e in splits["train"] for i in e["issues"])
print("[train] issue counts:", dict(issue_counts.most_common()))

print("\n=== 20 random training examples to spot-check ===")
for lang, text, expected in rng.sample(splits["train"], 20):
    print(f"\n[{lang}] {text}\n  -> {json.dumps(expected, ensure_ascii=False)}")
print("\n✅ Step 2 done when every label above is right.")
