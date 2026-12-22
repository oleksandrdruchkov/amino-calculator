"""Short public article about amino acids, in Ukrainian and English."""

import streamlit as st

from ui_state import keep_calculator_state

st.set_page_config(
    page_title="Amino acids | AminoCalc",
    page_icon="🥗",
    layout="centered",
    initial_sidebar_state="collapsed",
)
keep_calculator_state()

ARTICLE = {
    "en": """
# Amino acids in the human body

Proteins are chains of amino acids. The human body builds them from **21 amino acids**:
20 standard ones and the rare selenocysteine. [Nine are essential][who]: the body cannot
make them in the amounts it needs, so they have to come from food.

## The 9 essential amino acids

| Amino acid | What it does besides building protein |
|---|---|
| Histidine | Precursor of histamine and carnosine ([source][his]) |
| Isoleucine | Involved in glucose metabolism and immune function ([source][ile]) |
| Leucine | Switches on the growth signal mTORC1 ([source][leu]) |
| Lysine | Precursor of carnitine ([source][lys]) |
| Methionine | Main donor of methyl groups, precursor of cysteine ([source][met]) |
| Phenylalanine | Precursor of tyrosine ([source][phe]) |
| Threonine | Needed for the mucins that protect the gut lining; mostly animal data ([source][thr]) |
| Tryptophan | The only precursor of serotonin ([source][trp]) |
| Valine | Energy source for muscle ([source][val]) |

## The other 12

The body can make these itself: alanine, arginine, asparagine, aspartate, cysteine,
glutamate, glutamine, glycine, proline, selenocysteine, serine and tyrosine.

- **Sometimes food matters too.** Arginine and glutamine are *conditionally essential*:
  in some conditions, such as severe illness, the body may not make enough
  ([overview][who], [glutamine][gln]).
- **Two depend on essential ones.** Cysteine is made from methionine and tyrosine from
  phenylalanine. That is why AminoCalc counts them in pairs: Met + Cys and Phe + Tyr.

## Not only protein

- **Free amino acids** also work on their own. [GABA][gaba] calms signalling in the brain,
  and [ornithine][orn] and citrulline help remove excess nitrogen as urea.
- **Some are altered inside a finished protein.** Hydroxyproline, made from proline,
  [stabilises collagen][hyp].

New compounds and modifications are still being described, so there is no final list of
these two groups.

## What this means for your plate

If a meal is short of one essential amino acid, that one limits how well the body can use
the rest for building protein. It is called the **limiting amino acid**, and AminoCalc
finds it for you. Combining foods helps: grains are usually low in lysine, while legumes
are rich in it but lower in methionine.
""",
    "uk": """
# Амінокислоти в організмі людини

Білки — це ланцюжки амінокислот. Організм людини будує їх із **21 амінокислоти**:
20 стандартних і рідкісного селеноцистеїну. [Дев’ять із них незамінні][who]: організм
не може виробити їх у потрібній кількості, тому вони мають надходити з їжею.

## 9 незамінних амінокислот

| Амінокислота | Що робить, крім побудови білка |
|---|---|
| Гістидин | Попередник гістаміну й карнозину ([джерело][his]) |
| Ізолейцин | Бере участь в обміні глюкози та роботі імунітету ([джерело][ile]) |
| Лейцин | Вмикає сигнал росту mTORC1 ([джерело][leu]) |
| Лізин | Попередник карнітину ([джерело][lys]) |
| Метіонін | Головний донор метильних груп, попередник цистеїну ([джерело][met]) |
| Фенілаланін | Попередник тирозину ([джерело][phe]) |
| Треонін | Потрібен для муцинів, що захищають слизову кишківника; дані переважно на тваринах ([джерело][thr]) |
| Триптофан | Єдиний попередник серотоніну ([джерело][trp]) |
| Валін | Джерело енергії для м’язів ([джерело][val]) |

## Решта 12

Їх організм може виробляти сам: аланін, аргінін, аспарагін, аспартат, гліцин, глутамат,
глутамін, пролін, селеноцистеїн, серин, тирозин і цистеїн.

- **Іноді потрібна й їжа.** Аргінін і глутамін *умовно незамінні*: за деяких станів,
  наприклад під час тяжкої хвороби, власного синтезу може не вистачати
  ([огляд][who], [глутамін][gln]).
- **Дві залежать від незамінних.** Цистеїн утворюється з метіоніну, а тирозин із
  фенілаланіну. Тому AminoCalc рахує їх парами: Met + Cys і Phe + Tyr.

## Не лише білок

- **Вільні амінокислоти** працюють і самостійно. [ГАМК][gaba] гальмує сигнали в мозку,
  а [орнітин][orn] і цитрулін допомагають виводити зайвий азот у вигляді сечовини.
- **Деякі змінюються вже в готовому білку.** Гідроксипролін, що утворюється з проліну,
  [стабілізує колаген][hyp].

Нові сполуки та зміни описують і досі, тож остаточного переліку цих двох груп немає.

## Що це означає для вашої тарілки

Якщо в їжі бракує однієї незамінної амінокислоти, саме вона обмежує використання решти
для побудови білка. Її називають **лімітуючою**, і AminoCalc знаходить її за вас.
Допомагає поєднання продуктів: у зернових зазвичай мало лізину, а бобові багаті на нього,
але мають менше метіоніну.
""",
}

PUBMED_IDS = {
    "who": 32496725,
    "his": 32235743,
    "ile": 30843485,
    "leu": 26449471,
    "lys": 33322546,
    "met": 33000159,
    "phe": 17443661,
    "thr": 21622125,
    "trp": 31825083,
    "val": 29755574,
    "gln": 30360490,
    "gaba": 12467378,
    "orn": 27978498,
    "hyp": 19940144,
}
LINKS = "\n".join(
    f"[{key}]: https://pubmed.ncbi.nlm.nih.gov/{pmid}/" for key, pmid in PUBMED_IDS.items()
)

LANGUAGES = {"uk": "Українська", "en": "English"}
BACK = {"uk": "До калькулятора", "en": "Back to the calculator"}
NOTE = {
    "uk": "Освітній матеріал, не медична порада. Посилання ведуть на джерела в PubMed.",
    "en": "Educational material, not medical advice. Links lead to sources in PubMed.",
}

# ?lang=uk or ?lang=en wins; otherwise follow the browser language
if "article_lang" not in st.session_state:
    requested = st.query_params.get("lang")
    if requested not in LANGUAGES:
        requested = "uk" if (st.context.locale or "").lower().startswith("uk") else "en"
    st.session_state.article_lang = requested

lang = st.radio(
    "Мова / Language",
    list(LANGUAGES),
    format_func=LANGUAGES.get,
    key="article_lang",
    horizontal=True,
    label_visibility="collapsed",
)
st.query_params["lang"] = lang

st.markdown(f"{ARTICLE[lang]}\n\n{LINKS}")
st.divider()
st.caption(NOTE[lang])
st.page_link("app.py", label=BACK[lang], icon="⬅️")
