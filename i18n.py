"""English build of the page: the French template (templates/index.html, templates/page.html) stays the source of
truth; `translate()` swaps every user-facing French string for its English twin before the placeholders are filled.
Keys are exact substrings of the templates (with quotes/tags where a bare word would collide with data: the aisle
names, regexes and product fields must stay French because they match the scraped data). `check_english()` fails
the build if French survives in the English output, so a new French string cannot ship untranslated."""
from __future__ import annotations

import re

# aisle names as displayed on the English page (the data keeps the French names; see catLabel() in the page)
CAT_LABELS_EN = {
    "Viandes": "Meat", "Volailles": "Poultry", "Fruits de mer - Poissons": "Seafood - Fish", "Charcuterie": "Deli meats",
    "Fruits - Légumes - Noix": "Fruits - Vegetables - Nuts", "Produits laitiers - Glaces": "Dairy - Ice cream",
    "Pâtes - Farines - Oeufs": "Pasta - Flour - Eggs", "Céréales - Gruau - Riz": "Cereal - Oats - Rice",
    "Boulangerie - Pâtisserie": "Bakery - Pastry", "Conserves - Prêt-à-manger - Soupes": "Canned - Ready meals - Soups",
    "Condiments - Huiles - Sauces": "Condiments - Oils - Sauces", "Confitures - Tartinades - Sirops": "Jams - Spreads - Syrups",
    "Aliments surgelés": "Frozen foods", "Biologique - Naturel": "Organic - Natural", "Café - Thés - Tisanes": "Coffee - Tea - Herbal tea",
    "Boissons - Eau - Jus": "Drinks - Water - Juice", "Biscuits - Collations - Friandises": "Cookies - Snacks - Candy",
    "Bières - Vins": "Beer - Wine", "Soins du corps - Beauté": "Body care - Beauty", "Produits ménagers": "Household",
    "Produits pour les bébés": "Baby", "Produits pour les animaux": "Pets", "Contenants - Outils - Papiers": "Containers - Tools - Paper",
    "Divers": "Miscellaneous",
}

EN: dict[str, str] = {
    # ---- head
    "<title>{{name}} : spéciaux d'épicerie de la semaine au Québec</title>": "<title>{{name}}: this week's grocery deals in Québec</title>",
    'content="{{name}} : spéciaux d\'épicerie de la semaine au Québec"': 'content="{{name}}: this week\'s grocery deals in Québec"',
    'tooldescription="Rechercher un produit ou une marque parmi les spéciaux de la semaine"': 'tooldescription="Search this week\'s deals by product or brand"',
    'tooldescription="Remplir un panier équilibré avec les meilleurs spéciaux pour le budget et le nombre de personnes indiqués"': 'tooldescription="Fill a balanced basket with the best deals for the given budget and number of people"',
    # ---- header / store bar
    "<small>Commandité par</small>": "<small>Sponsored by</small>",
    '<span class="k">Commandité par</span>': '<span class="k">Sponsored by</span>',
    '<span id="aisle-label">Bouffe</span>': '<span id="aisle-label">Food</span>',
    '<span class="dd-title">Rayons</span>': '<span class="dd-title">Aisles</span>',
    'aria-label="Rayons"': 'aria-label="Aisles"',
    'data-q="food">Bouffe</button>': 'data-q="food">Food</button>',
    'data-q="all">Tout</button>': 'data-q="all">All</button>',
    'data-q="none">Aucun</button>': 'data-q="none">None</button>',
    'placeholder="Je cherche…"': 'placeholder="Search…"',
    'aria-label="Chercher"': 'aria-label="Search"',
    '<small id="updated">Circulaires de la semaine</small>': '<small id="updated">This week\'s flyers</small>',
    'title="Mes favoris"': 'title="My favourites"',
    'title="Ma liste"': 'title="My list"',
    "<small>Ma liste</small>": "<small>My list</small>",
    '<b id="cart-top">0 $</b>': '<b id="cart-top">$0</b>',
    'aria-label="Magasins"': 'aria-label="Stores"',
    # ---- hero / planner
    '<h1><span class="nb">Qu\'est-ce</span> qu\'on mange cette semaine ?</h1>': '<h1><span class="nb">What\'s</span> for dinner this week?</h1>',
    "Dis-nous ton budget : on choisit les meilleurs spéciaux des magasins cochés, avec des idées de repas et la liste par magasin.":
        "Tell us your budget: we pick the best deals from the stores you checked, with meal ideas and a list per store.",
    '<label for="people">Personnes</label>': '<label for="people">People</label>',
    ">Planifier la semaine</button>": ">Plan my week</button>",
    " Menu détaillé par Claude</button>": " Detailed menu by Claude</button>",
    'aria-expanded="false">Repas, diète, envies <svg': 'aria-expanded="false">Meals, diet, cravings <svg',
    '<label for="meals">Repas couverts</label>': '<label for="meals">Meals to cover</label>',
    '<label for="notes">Diète, à éviter, envies</label>': '<label for="notes">Diet, things to avoid, cravings</label>',
    'placeholder="ex. sans porc · envie de tacos · végé 3 soirs"': 'placeholder="e.g. no pork · craving tacos · veggie 3 nights"',
    '<span class="k">Protéine de la semaine</span>': '<span class="k">Protein of the week</span>',
    'id="best-jump" type="button">Voir</button>': 'id="best-jump" type="button">See</button>',
    '<h2 id="plan-title">Panier suggéré</h2>': '<h2 id="plan-title">Suggested basket</h2>',
    " Tout ajouter à ma liste</button>": " Add everything to my list</button>",
    " Arrêter</button>": " Stop</button>",
    " Autre menu</button>": " Another menu</button>",
    "> Copier</button>": "> Copy</button>",
    ">Copier</button>": ">Copy</button>",
    # ---- aisles / picks / sponsor / install
    "Tous les rayons": "All aisles",
    ">Inclure la maison</button>": ">Include non-food</button>",
    'aria-label="Précédent"': 'aria-label="Previous"',
    'aria-label="Suivant"': 'aria-label="Next"',
    '<h2 id="coups-de-coeur">Coups de cœur</h2>': '<h2 id="coups-de-coeur">Top picks</h2>',
    "Meilleurs $ / 100 g dans les magasins cochés": "Best $ / 100 g in the stores you checked",
    "Découvrir {{sponsor_name}}": "Discover {{sponsor_name}}",
    "Pour Claude Code et Codex": "For Claude Code and Codex",
    "Planifie tes épiceries, et tes recettes, dans ton assistant IA": "Plan your groceries, and your recipes, in your AI assistant",
    "Une commande installe le skill <b>panier</b> ; ensuite dis « planifie mes épiceries pour 120 $ » : il bâtit le menu à partir des spéciaux de la semaine, la liste par magasin, et te propose les <b>recettes avec les étapes de préparation et de cuisson</b>.":
        "One command installs the <b>panier</b> skill; then say \"plan my groceries for $120\": it builds the menu from this week's deals, the list per store, and suggests <b>recipes with preparation and cooking steps</b>.",
    # ---- deals / sort
    '<h2 id="speciaux">Spéciaux</h2>': '<h2 id="speciaux">Deals</h2>',
    'aria-label="Trier"': 'aria-label="Sort"',
    ">Trier : prix<": ">Sort: price<", ">Trier : $ / 100 g<": ">Sort: $ / 100 g<", ">Trier : nom<": ">Sort: name<", ">Trier : magasin<": ">Sort: store<",
    # ---- how it works
    '<h2 id="comment-ca-marche">Comment ça marche</h2>': '<h2 id="comment-ca-marche">How it works</h2>',
    "<b>{{name}}</b> regroupe chaque jour les <b>{{n_deals}} spéciaux</b> de <b>{{n_stores}} bannières</b> du Québec ({{stores_list}}) pour la semaine du {{week_start_fr}} au {{week_end_fr}}, classés dans {{n_cats}} rayons avec le prix au 100 g. Relevé du {{snapshot_fr}}.":
        "Every day <b>{{name}}</b> gathers the <b>{{n_deals}} deals</b> from <b>{{n_stores}} banners</b> in Québec ({{stores_list}}) for the week of {{week_start_fr}} to {{week_end_fr}}, sorted into {{n_cats}} aisles with the price per 100 g. Collected {{snapshot_fr}}.",
    "<li><b>Coche tes magasins</b> dans la barre du haut : les prix, les coups de cœur et le planificateur se recalculent.</li>":
        "<li><b>Check your stores</b> in the top bar: prices, top picks and the planner update instantly.</li>",
    "<li><b>Entre ton budget</b> et le nombre de personnes, puis « Planifier la semaine » : une sélection équilibrée, des idées de repas et la liste par magasin, calculées dans ton navigateur.</li>":
        "<li><b>Enter your budget</b> and the number of people, then \"Plan my week\": a balanced selection, meal ideas and a list per store, computed in your browser.</li>",
    "<li><b>Ajoute à ta liste</b> ce que tu veux, crée ta clé, et retrouve-la sur ton téléphone à l'épicerie.</li>":
        "<li><b>Add whatever you want</b> to your list, create your key, and find it on your phone at the store.</li>",
    "Meilleure protéine au kilo cette semaine : {{best_line}}.": "Cheapest protein per kilo this week: {{best_line}}.",
    '<h2 id="questions-frequentes">Questions fréquentes</h2>': '<h2 id="questions-frequentes">Frequently asked questions</h2>',
    # ---- about / footer
    '<h2 id="about">À propos</h2>': '<h2 id="about">About</h2>',
    "{{name}} est un projet gratuit de ": "{{name}} is a free project by ",
    "Les données proviennent des circulaires hebdomadaires publiées par chaque bannière ; elles sont relevées automatiquement tous les matins et lors du changement de circulaire le jeudi.":
        "The data comes from the weekly flyers each banner publishes; it is collected automatically every morning and when flyers change on Thursdays.",
    ">En savoir plus<": ">Learn more<",
    "Tous les spéciaux de la semaine des épiceries et pharmacies du Québec, mis à jour chaque jour, avec un planificateur de menu selon ton budget.":
        "Every weekly deal from Québec grocery stores and pharmacies, updated daily, with a menu planner for your budget.",
    '<div class="ft-h">Circulaires officielles</div>': '<div class="ft-h">Official flyers</div>',
    '<div class="ft-h">Le site</div>': '<div class="ft-h">The site</div>',
    '<div class="ft-h">Un projet de</div>': '<div class="ft-h">A project by</div>',
    'href="{{url}}/services/">Services</a>': 'href="{{url}}/en/services/">Services</a>',
    'href="{{url}}/prix/">Prix</a>': 'href="{{url}}/en/pricing/">Pricing</a>',
    'href="{{url}}/actualites/">Actualités</a>': 'href="{{url}}/en/news/">News</a>',
    'href="{{url}}/a-propos/">À propos</a>': 'href="{{url}}/en/about/">About</a>',
    'href="{{url}}/contact/">Contact</a>': 'href="{{url}}/en/contact/">Contact</a>',
    "Les logos et images de produits appartiennent à leurs propriétaires.": "Logos and product images belong to their owners.",
    "Le menu est généré par une IA : les quantités et les prix réguliers sont des estimations.": "The menu is generated by an AI: quantities and regular prices are estimates.",
    "Statistiques d'utilisation anonymes (budget, magasins, items choisis), aucune donnée personnelle ; respect du signal « Do Not Track ».":
        "Anonymous usage statistics (budget, stores, chosen items), no personal data; the \"Do Not Track\" signal is honoured.",
    # ---- cart drawer
    'aria-label="Ton panier"': 'aria-label="Your basket"',
    "<h2>Ma liste d'épicerie</h2>": "<h2>My grocery list</h2>",
    'aria-label="Fermer"': 'aria-label="Close"',
    '<b id="dr-total">0 $</b>': '<b id="dr-total">$0</b>',
    ">Copier la liste</button>": ">Copy the list</button>",
    ">Vider</button>": ">Clear</button>",
    "<b>Retrouver cette liste à l'épicerie</b>": "<b>Find this list at the store</b>",
    "Garde ta liste sur ton téléphone ou un autre appareil, sans compte.": "Keep your list on your phone or another device, no account needed.",
    ">Créer ma clé de panier</button>": ">Create my basket key</button>",
    ">J'ai déjà une clé</button>": ">I already have a key</button>",
    ">Retrouver</button>": ">Retrieve</button>",
    "<span>Ta clé</span>": "<span>Your key</span>",
    "Scanne ce code avec ton téléphone, ou ouvre le lien :": "Scan this code with your phone, or open the link:",
    'placeholder="ton@courriel.com"': 'placeholder="you@email.com"',
    ">M'envoyer le lien</button>": ">Email me the link</button>",
    ">Oublier cette clé sur cet appareil</button>": ">Forget this key on this device</button>",
    # ---- script: labels
    "`Circulaires · mis à jour le ${fmtDate(D.snapshot)}`": "`Flyers · updated ${fmtDate(D.snapshot)}`",
    "`${deals.length} spéciaux · relevé du ${D.snapshot}`": "`${deals.length} deals · collected ${D.snapshot}`",
    "`chez <b>${esc([...S.stores][0])}</b> · présenté par <b>${esc(SP.name)}</b>`": "`at <b>${esc([...S.stores][0])}</b> · presented by <b>${esc(SP.name)}</b>`",
    "group('Bouffe', FOOD) + group('Maison', ": "group('Food', FOOD) + group('Home', ",
    "? 'Bouffe' :": "? 'Food' :",
    "'Aucun rayon'": "'No aisle'",
    "`${S.cats.size} rayons`": "`${S.cats.size} aisles`",
    "'Coche un magasin'": "'Check a store'",
    "'Copié ✓'": "'Copied ✓'",
    "'Copie impossible ici, sélectionne le texte à la main.'": "'Copy unavailable here, select the text manually.'",
    "`Budget ${money(budget)} · il te reste ${money(rest)}`": "`Budget ${money(budget)} · ${money(rest)} left`",
    "`Dépasse ton budget de ${money(-rest)}`": "`Over budget by ${money(-rest)}`",
    '<p class="dr-empty">Ta liste est vide.<br>Clique « + Ajouter » sur un spécial, ou « Planifier la semaine ».</p>':
        '<p class="dr-empty">Your list is empty.<br>Click "+ Add" on a deal, or "Plan my week".</p>',
    "' · <em>circulaire passée</em>'": "' · <em>past flyer</em>'",
    "`Ma liste d'épicerie, ${SITE.name || 'Panier de la semaine'} (${D.snapshot})`": "`My grocery list, ${SITE.name || 'Panier de la semaine'} (${D.snapshot})`",
    "${weightHint(d)} à ${rawPrice(d)} = ": "${weightHint(d)} at ${rawPrice(d)} = ",
    "`Total : ${money(cartTotal())}`": "`Total: ${money(cartTotal())}`",
    "? 'pqt' :": "? 'pk' :",
    "? 'un.' :": "? 'ea.' :",
    "'Synchronisé ✓'": "'Synced ✓'", "'Non synchronisé'": "'Not synced'", "'Hors ligne, sera resynchronisé'": "'Offline, will sync again'",
    "'Clé introuvable'": "'Key not found'", "'Erreur de synchronisation'": "'Sync error'", "'Hors ligne'": "'Offline'",
    "'Impossible de créer une clé pour le moment'": "'Cannot create a key right now'", "'Format : PANIER-XXXX-XXXX'": "'Format: PANIER-XXXX-XXXX'",
    "'Courriel envoyé ✓'": "'Email sent ✓'", "'Trop de courriels, réessaie plus tard'": "'Too many emails, try again later'", "'Envoi impossible'": "'Could not send'",
    "`Mes favoris · ${rows.length}`": "`My favourites · ${rows.length}`",
    "`${rows.length} spéciaux`": "`${rows.length} deals`",
    "'Aucun favori, clique le cœur sur un spécial.'": "'No favourites yet, click the heart on a deal.'",
    "'Rien ici, coche un magasin ou un rayon.'": "'Nothing here, check a store or an aisle.'",
    "'Réduire'": "'Show less'",
    "`Voir les ${list.length} ": "`See all ${list.length} ",
    'aria-label="J\'aime"': 'aria-label="Like"', 'aria-label="Moins"': 'aria-label="Less"', 'aria-label="Plus"': 'aria-label="More"',
    "+ Ajouter": "+ Add",
    # ---- script: planner groups, dishes, days, plan output
    'k: "Protéine",': 'k: "Protein",', 'k: "Fruits & légumes",': 'k: "Fruits & vegetables",', 'k: "Laitier",': 'k: "Dairy",', 'k: "Garde-manger",': 'k: "Pantry",',
    "'Protéines'": "'Proteins'", "'Fruits & légumes'": "'Fruits & vegetables'", "'Laitier & oeufs'": "'Dairy & eggs'", "'Garde-manger'": "'Pantry'",
    "k: 'Boulangerie',": "k: 'Bakery',", "k: 'Surgelés',": "k: 'Frozen',", "'Mes choix'": "'My picks'",
    "['Souper simple']": "['Simple supper']", "['Pâtes du garde-manger']": "['Pantry pasta']",
    "['Poulet rôti avec légumes', 'Soupe poulet & nouilles avec les restes']": "['Roast chicken with vegetables', 'Chicken noodle soup with the leftovers']",
    "['Poulet au four et riz', 'Fajitas de poulet', 'Bols de poulet et légumes']": "['Baked chicken and rice', 'Chicken fajitas', 'Chicken and vegetable bowls']",
    "['Dinde rôtie', 'Sandwichs de dinde']": "['Roast turkey', 'Turkey sandwiches']",
    "['Sauce à spaghetti', 'Tacos', 'Burgers maison']": "['Spaghetti sauce', 'Tacos', 'Homemade burgers']",
    "['Steak et pommes de terre', 'Sauté de bœuf aux légumes']": "['Steak and potatoes', 'Beef and vegetable stir-fry']",
    "['Bœuf braisé à la mijoteuse', 'Ragoût de bœuf']": "['Slow-cooker braised beef', 'Beef stew']",
    "['Rôti de porc et légumes racines', 'Sauté de porc au gingembre', 'Sandwichs au porc']": "['Pork roast with root vegetables', 'Ginger pork stir-fry', 'Pork sandwiches']",
    "['Porc effiloché à la mijoteuse', 'Sandwichs de porc effiloché']": "['Slow-cooker pulled pork', 'Pulled pork sandwiches']",
    "['Côtes levées au four']": "['Oven-baked ribs']",
    "['Saucisses grillées et légumes', 'Pâtes aux saucisses']": "['Grilled sausages and vegetables', 'Sausage pasta']",
    "['Déjeuner-souper : œufs, bacon, rôties', 'Quiche au jambon']": "['Breakfast for dinner: eggs, bacon, toast', 'Ham quiche']",
    "['Saumon au four et légumes', 'Bols de saumon et riz']": "['Baked salmon and vegetables', 'Salmon rice bowls']",
    "['Crevettes à l’ail et pâtes', 'Sauté de crevettes']": "['Garlic shrimp pasta', 'Shrimp stir-fry']",
    "['Poisson pané maison', 'Tacos de poisson']": "['Homemade breaded fish', 'Fish tacos']",
    "['Pâtes au thon', 'Sandwichs au thon']": "['Tuna pasta', 'Tuna sandwiches']",
    "['Tofu général Tao', 'Sauté de tofu et légumes']": "['General Tao tofu', 'Tofu and vegetable stir-fry']",
    "['Chili végé', 'Curry de lentilles']": "['Veggie chili', 'Lentil curry']",
    "['Omelette aux légumes', 'Frittata']": "['Vegetable omelette', 'Frittata']",
    "['Boulettes d’agneau', 'Agneau braisé']": "['Lamb meatballs', 'Braised lamb']",
    "['Escalopes de veau', 'Veau parmigiana']": "['Veal cutlets', 'Veal parmigiana']",
    "['Canard rôti']": "['Roast duck']",
    "['Pizza maison', 'Planche de charcuteries et salade']": "['Homemade pizza', 'Charcuterie board and salad']",
    "['Lundi', 'Mardi', 'Mercredi', 'Jeudi', 'Vendredi', 'Samedi', 'Dimanche']": "['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']",
    '<h3 id="rayon-${': '<h3 id="aisle-${',
    "<h3>Idées de repas</h3>": "<h3>Meal ideas</h3>",
    '<span class="w">avec ${esc(m.side)}</span>': '<span class="w">with ${esc(m.side)}</span>',
    "<h3>Liste par magasin</h3>": "<h3>List by store</h3>",
    "<th>Qté</th><th>Prix</th>": "<th>Qty</th><th>Price</th>",
    "Sous-total ${esc(store)}": "Subtotal ${esc(store)}",
    "Sélection calculée sans IA à partir des meilleurs prix au 100 g des circulaires. Les quantités sont en unités ou paquets ; pour les items vendus au poids, le coût suppose un paquet typique (poids indiqué). Les basiques (${(H.staples || []).slice(0, 6).join(', ')}…) sont supposés en réserve.":
        "Selection computed without AI from the best flyer prices per 100 g. Quantities are units or packages; for items sold by weight the cost assumes a typical package (weight shown). Staples (${(H.staples || []).slice(0, 6).join(', ')}…) are assumed to be on hand.",
    "`Panier suggéré pour ${": "`Suggested basket for ${",
    '<div class="sum">${money(r.total)} sur <b>${money(r.B)}</b>': '<div class="sum">${money(r.total)} of <b>${money(r.B)}</b>',
    "${r.P} personne${r.P > 1 ? 's' : ''}": "${r.P} ${r.P > 1 ? 'people' : 'person'}",
    # ---- script: AI menu
    "'Tu as refusé l’accès à Claude pour cette page.'": "'You declined Claude access for this page.'",
    "'Claude n’est pas disponible sur ce compte.'": "'Claude is not available on this account.'",
    "'Limite atteinte pour cette heure, réessaie un peu plus tard.'": "'Hourly limit reached, try again a bit later.'",
    "'Le menu par Claude a atteint sa limite du jour. Le panier suggéré fonctionne toujours !'": "'The Claude menu reached its daily limit. The suggested basket still works!'",
    "'Reconnecte-toi à Claude, puis réessaie.'": "'Sign in to Claude again, then retry.'",
    "'Claude a décliné cette demande. Change les notes et réessaie.'": "'Claude declined this request. Change the notes and retry.'",
    "'Réponse vide, simplifie la demande.'": "'Empty answer, simplify the request.'",
    "'Trop de spéciaux pour une seule demande, décoche des magasins.'": "'Too many deals for one request, uncheck some stores.'",
    "'Interruption réseau, réessaie.'": "'Network interruption, retry.'",
    "' Claude réfléchit…'": "' Claude is thinking…'", "' Menu détaillé par Claude'": "' Detailed menu by Claude'",
    "'Menu de la semaine par Claude'": "'This week\\'s menu by Claude'",
    '<p class="thinking">Claude réfléchit</p>': '<p class="thinking">Claude is thinking</p>',
    "`${p.n} spéciaux · ${p.stores.join(', ')}`": "`${p.n} deals · ${p.stores.join(', ')}`",
    "'Réponse coupée, réduis le nombre de magasins ou de repas.'": "'Answer cut short, reduce the number of stores or meals.'",
    # ---- English product names (translate.py cache → web/deals-en.js), loaded by the English page only
    '<script src="deals.js"></script>\n': '<script src="deals.js"></script>\n<script src="deals-en.js"></script>\n',
    # ---- sub-page template (templates/page.html)
    ">Accueil</a>": ">Home</a>",
    '<a class="brand" href="{{url}}/">': '<a class="brand" href="{{url}}/en/">',
    'href="{{url}}/">Spéciaux de la semaine</a>': 'href="{{url}}/en/">This week\'s deals</a>',
}

# French that may legitimately survive in the English page: data keys (aisle names, matched against deals.js),
# regexes over product descriptions, brand names.
ALLOWED_FR = list(CAT_LABELS_EN) + ["Panier de la semaine", "DE LA SEMAINE", "Gestion Velora", "Votre tranquillité. Notre affaire.",
                                    "Québec", "Montréal", "Voir variétés", "Café", "café", "Version française"]
_FR_MARK = re.compile(r"[àâçéèêëîïôûùüÿœ]|\b(?:les|des|une|pour|avec|dans|sur|est|sont|semaine|liste|magasin|rayon|spéciaux|clé|ton|tes|mes|personnes?|chez|sur)\b", re.I)


def translate(text: str, lang: str) -> str:
    """Apply the English dictionary (longest key first, so a phrase wins over a word it contains)."""
    if lang != "en":
        return text
    for k in sorted(EN, key=len, reverse=True):
        text = text.replace(k, EN[k])
    return text


def check_english(html: str, where: str) -> None:
    """Raise if French is still visible in an English page: text nodes, translatable attributes, quoted JS strings.
    Regex literals and the allowed data strings are ignored."""
    body = re.sub(r"<style>.*?</style>", "", html, flags=re.S)
    body = re.sub(r'<script type="application/ld\+json">.*?</script>', "", body, flags=re.S)
    body = re.sub(r"<!-- Lucide icons.*?</svg>\n", "", body, flags=re.S)
    body = re.sub(r"/(?:\\.|[^/\n])+/[gimsuy]*", "/re/", body)              # regex literals over product text
    body = re.sub(r"const STOP = new Set\(\[.*?\]\)", "", body)              # French stopwords used to match product names
    for a in ALLOWED_FR:
        body = body.replace(a, "")
    bad = []
    for m in re.finditer(r">([^<{]*?)<|(?:alt|aria-label|placeholder|title|content|tooldescription)=\"([^\"]*)\"|'([^'\n]{3,})'|`([^`\n]{3,})`", body):
        s = next(g for g in m.groups() if g is not None).strip()
        if s and _FR_MARK.search(s) and not s.startswith(("{{", "http")):
            bad.append(s[:90])
    if bad:
        raise SystemExit(f"{where}: French left in the English build, add these to i18n.EN:\n  " + "\n  ".join(dict.fromkeys(bad)))
