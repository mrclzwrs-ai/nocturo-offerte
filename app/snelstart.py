"""Snelstart-cursus "Verkopen met je kantoor" (dec 2026).

Vijf korte lessen uit Marcels methode Verkopen blijft mensenwerk, elk met een opdracht in het kantoor.
Gratis in het kantoor, in 5 talen; aan het eind de verwijzing naar de hele cursus (Payhip).
Opmaak: alinea's gescheiden door een witregel, **vet** mag.
"""
import html
import re

CURSUS_URL = "https://payhip.com/Verkopenblijftmensenwerk"

UI = {
    "titel": ["Verkopen met je kantoor", "Selling with your office", "Verkaufen mit Ihrem Büro", "Vendre avec votre bureau", "Vender con tu oficina"],
    "sub": ["Snelstart in 5 korte lessen, uit 50 jaar verkoopervaring. Elke les eindigt met iets wat je meteen in je kantoor doet.",
            "A quick start in 5 short lessons, from 50 years of sales experience. Every lesson ends with something you do right away in your office.",
            "Schnellstart in 5 kurzen Lektionen, aus 50 Jahren Verkaufserfahrung. Jede Lektion endet mit etwas, das Sie sofort in Ihrem Büro tun.",
            "Démarrage rapide en 5 courtes leçons, issues de 50 ans d'expérience de vente. Chaque leçon se termine par une action à faire tout de suite dans votre bureau.",
            "Inicio rápido en 5 lecciones cortas, con 50 años de experiencia en ventas. Cada lección termina con algo que haces enseguida en tu oficina."],
    "les": ["Les", "Lesson", "Lektion", "Leçon", "Lección"],
    "doe": ["Doe het nu in je kantoor", "Do it now in your office", "Jetzt in Ihrem Büro umsetzen", "À faire maintenant dans votre bureau", "Hazlo ahora en tu oficina"],
    "vorige": ["← Vorige les", "← Previous lesson", "← Vorige Lektion", "← Leçon précédente", "← Lección anterior"],
    "volgende": ["Volgende les →", "Next lesson →", "Nächste Lektion →", "Leçon suivante →", "Siguiente lección →"],
    "overzicht": ["Alle lessen", "All lessons", "Alle Lektionen", "Toutes les leçons", "Todas las lecciones"],
    "start": ["Begin met les 1", "Start with lesson 1", "Mit Lektion 1 beginnen", "Commencer la leçon 1", "Empieza con la lección 1"],
    "slot_titel": ["Dit was de snelstart", "That was the quick start", "Das war der Schnellstart", "C'était le démarrage rapide", "Este fue el inicio rápido"],
    "slot_tekst": ["Je kent nu de kern: weet voor wie je het doet, maak contact in de eerste seconden, laat zien wat het oplevert, neem de bezwaren weg en laat kiezen tussen twee ja's. Het kantoor doet het zware werk. Maar verkopen blijft mensenwerk.\n\nWil je het hele vak leren, met alle stappen, verhalen, werkbladen en een cursusleider die met je meedenkt? Neem dan de cursus **Verkopen blijft mensenwerk**. De eerste les is gratis.",
                   "You now know the core: know who it's for, make contact in the first seconds, show what it delivers, remove the objections and let people choose between two yeses. The office does the heavy lifting. But selling is still people's work.\n\nWant to learn the whole craft, with every step, the stories, worksheets and a course guide who thinks along with you? Take the course **Selling is still people's work**. The first lesson is free. (The full course is currently in Dutch.)",
                   "Sie kennen jetzt den Kern: wissen, für wen Sie es tun, in den ersten Sekunden Kontakt herstellen, zeigen, was es bringt, Einwände ausräumen und zwischen zwei Ja wählen lassen. Das Büro erledigt die schwere Arbeit. Aber Verkaufen bleibt Menschenarbeit.\n\nMöchten Sie das ganze Handwerk lernen, mit allen Schritten, Geschichten, Arbeitsblättern und einem Kursbegleiter, der mitdenkt? Dann nehmen Sie den Kurs **Verkaufen bleibt Menschenarbeit**. Die erste Lektion ist kostenlos. (Der vollständige Kurs ist derzeit auf Niederländisch.)",
                   "Vous connaissez maintenant l'essentiel : savoir pour qui vous le faites, créer le contact dès les premières secondes, montrer ce que cela apporte, lever les objections et faire choisir entre deux oui. Le bureau fait le gros du travail. Mais vendre reste un travail humain.\n\nVous voulez apprendre tout le métier, avec toutes les étapes, les histoires, les fiches et un guide de cours qui réfléchit avec vous ? Suivez le cours **Vendre reste un travail humain**. La première leçon est gratuite. (Le cours complet est actuellement en néerlandais.)",
                   "Ya conoces lo esencial: saber para quién lo haces, conectar en los primeros segundos, mostrar lo que aporta, eliminar las objeciones y dejar elegir entre dos síes. La oficina hace el trabajo pesado. Pero vender sigue siendo cosa de personas.\n\n¿Quieres aprender todo el oficio, con todos los pasos, historias, fichas y un guía del curso que piensa contigo? Haz el curso **Vender sigue siendo cosa de personas**. La primera lección es gratis. (Por ahora el curso completo está en neerlandés.)"],
    "slot_knop": ["Gratis eerste les van de hele cursus", "Free first lesson of the full course", "Kostenlose erste Lektion des ganzen Kurses", "Première leçon gratuite du cours complet", "Primera lección gratis del curso completo"],
    "kaart": ["Nieuw in je kantoor: 5 korte lessen over hoe je online verkoopt, met elke keer een opdracht in het kantoor. Gratis.",
              "New in your office: 5 short lessons on how to sell online, each with a task in the office. Free.",
              "Neu in Ihrem Büro: 5 kurze Lektionen darüber, wie Sie online verkaufen, jeweils mit einer Aufgabe im Büro. Kostenlos.",
              "Nouveau dans votre bureau : 5 courtes leçons pour vendre en ligne, chacune avec une tâche dans le bureau. Gratuit.",
              "Nuevo en tu oficina: 5 lecciones cortas sobre cómo vender en línea, cada una con una tarea en la oficina. Gratis."],
    "kaart_knop": ["Begin de snelstart", "Start the quick start", "Schnellstart beginnen", "Commencer", "Empezar"],
}

# Per les: titel, tekst, opdracht, link in het kantoor, knoptekst.
LESSEN = {
"nl": [
 {"titel": "Weet voor wie je het doet",
  "tekst": """Toen ik vroeger langs de deuren ging, wist ik bij elke deur precies wie er achter zat: een gezin, een oud vrouwtje, een jonge vent die net was gaan samenwonen. Elke deur kreeg zijn eigen verhaal.

Online kan dat niet. Je staat niet voor één deur, je staat voor duizenden tegelijk. Wie iedereen probeert aan te spreken, spreekt niemand aan. Daarom begint verkopen online met één vraag:

**Welk probleem los ik op, en wie heeft dat probleem?**

Een kapper verkoopt geen knipbeurt. Hij verkoopt "er weer netjes uitzien voor het feest van zaterdag". Een kaarsenwinkel verkoopt geen kaarsen, maar een gezellige avond thuis. Als je weet welk probleem je oplost, weet je ook wie je klant is. Dan weet je waar hij zit, wat hij leest en waar hij wakker van ligt.

Dat is geen trucje. Het is gewoon goed voorbereid aan de deur staan.""",
  "opdracht": "Ga naar **Voor wie werk je?** en laat het kantoor je website bekijken. Het kantoor zoekt uit wie jouw klanten zijn en welk probleem jij voor ze oplost. Lees het rustig door. Klopt het? Dan heb je de basis voor alles wat hierna komt.",
  "link": "/klanten", "knop": "Naar Voor wie werk je?"},
 {"titel": "De eerste seconden zijn je voordeur",
  "tekst": """Aan de deur had ik maar een paar tellen. Een vriendelijk gezicht, een lichte lach, niet te dichtbij en niet te ver weg. In die eerste seconden besliste iemand of hij de deur open liet of dichtdeed.

Online is dat precies hetzelfde, alleen nog sneller. De eerste seconden van je filmpje zijn je voordeur. Duimt iemand verder, dan is de deur dicht.

Begin daarom nooit met "ik verkoop dit". Begin met iets wat de kijker herkent: een vraag, of een situatie uit zijn eigen leven. **"Ken je dat, dat je zaak vol mooie spullen staat en er komt niemand binnen?"** Dan denkt hij: dat ben ik. En dan blijft hij kijken.

Mensen kopen niet omdat jij iets wilt verkopen. Ze kopen omdat ze zich begrepen voelen.""",
  "opdracht": "Ga naar **Video Ads** en maak je eerste filmpje. Kijk daarna naar de eerste seconden: raakt de opening iets wat jouw klant herkent? Zo niet, pas dan je omschrijving aan en maak hem nog een keer.",
  "link": "/video", "knop": "Naar Video Ads"},
 {"titel": "Vertel niet wat het is, maar wat het oplevert",
  "tekst": """Vroeger verkocht ik auto's. Niemand kocht een auto om de motor. Ze kochten hem om op zondag met het hele gezin naar zee te kunnen.

Toch zie je online steeds hetzelfde: lijstjes met wat een product ís. Zoveel centimeter, zoveel gram, van dit materiaal gemaakt. Dat leest niemand.

Vertaal elk kenmerk naar wat het de klant oplevert. Niet "een kaars van 40 branduren", maar **"genoeg voor een hele maand gezellige avonden"**. Niet "waterdicht", maar "je kunt er gewoon mee de regen in".

Een handige vraag daarbij: **"... en daardoor kun je ..."** Zet die achter elk kenmerk, en je hebt je voordeel te pakken.""",
  "opdracht": "Ga naar **Video Ads** en herschrijf de omschrijving van een product of dienst: bij elk kenmerk zeg je wat het de klant oplevert. Maak er een nieuw filmpje van en vergelijk het met het vorige.",
  "link": "/video", "knop": "Naar Video Ads"},
 {"titel": "Neem de bezwaren weg voordat ze komen",
  "tekst": """Mijn gouden regel: **verkopen begint bij nee.** Als iemand meteen ja zegt, hoef je niet te verkopen. Het vak zit in het omdraaien van die nee.

Aan de deur kon ik een bezwaar horen en er meteen op ingaan. Online kan de klant niks terugzeggen. Hij denkt het alleen, en scrolt dan door. Daarom moet je de bezwaren vóór zijn.

Bij bijna alles komen dezelfde vijf terug: **het is te duur, werkt het wel, is het iets voor mij, het is te veel gedoe, en ken ik die club wel?**

Het mooiste antwoord op alle vijf tegelijk is een gratis proef, of een garantie. Dan zeg je eigenlijk: ik geloof er zo in, probeer het maar. Bevalt het niet, dan hoeft het niet. Daarmee haal je de drempel weg. Je vraagt geen groot ja, maar een klein, makkelijk ja.""",
  "opdracht": "Kies het bezwaar dat jouw klanten het vaakst hebben. Ga bij een klaar filmpje naar **Plaatsen** en zet er één zin bij in de tekst die dat bezwaar wegneemt, bijvoorbeeld een garantie, een proef of een ervaring van een klant.",
  "link": "/video", "knop": "Naar je filmpjes"},
 {"titel": "Laat kiezen tussen twee ja's, en luister daarna",
  "tekst": """Vraag je "wil je het wel of niet?", dan heb je twee uitkomsten: ja of nee. Vraag je "wil je de groene of de blauwe?", dan zijn er drie uitkomsten: groen, blauw of nee. Twee van de drie zijn een ja. Dat noem ik de **66/33-regel**.

Online werkt het net zo. Zet niet één knop tegenover niks, maar geef een keuze tussen twee ja's: "Begin met het maandpakket" of "Neem het jaarpakket". En geef een reden om het nú te doen, want online is "later" bijna altijd "nooit".

En daarna? Dan begint het eigenlijk pas. **Luister naar je klant en maak je beloften waar.** Een tevreden klant komt terug en vertelt het door. De nazorg van vandaag is het verkoopargument van morgen.

Kijk ook steeds wat werkt. Welk filmpje werd het meest bekeken, waar klikten mensen op? Doe meer van wat werkt, en leer van wat niks deed.""",
  "opdracht": "Ga naar **Video Ads**, open **Plaatsen** bij je beste filmpje en zet het online, met in de tekst een keuze tussen twee ja's. Kijk na een week hoe vaak het bekeken is, en maak je volgende filmpje met wat je hebt geleerd.",
  "link": "/video", "knop": "Naar Video Ads"},
],
"en": [
 {"titel": "Know who it's for",
  "tekst": """When I went door to door, I knew exactly who was behind every door: a family, an old lady, a young guy who had just moved in with his girlfriend. Every door got its own story.

Online you can't do that. You're not standing at one door, you're standing at thousands at once. If you try to talk to everyone, you talk to no one. That's why selling online starts with one question:

**What problem do I solve, and who has that problem?**

A hairdresser doesn't sell a haircut. He sells "looking sharp again for Saturday's party". A candle shop doesn't sell candles, it sells a cosy evening at home. Once you know which problem you solve, you know who your customer is. Then you know where he is, what he reads and what keeps him awake at night.

That's not a trick. It's simply standing at the door well prepared.""",
  "opdracht": "Go to **Who are you working for?** and let the office look at your website. The office works out who your customers are and which problem you solve for them. Read it calmly. Does it fit? Then you have the basis for everything that follows.",
  "link": "/klanten", "knop": "Go to Who are you working for?"},
 {"titel": "The first seconds are your front door",
  "tekst": """At the door I only had a few seconds. A friendly face, a light smile, not too close and not too far away. In those first seconds people decided whether to keep the door open or close it.

Online it's exactly the same, only faster. The first seconds of your video are your front door. If someone swipes on, the door is closed.

So never start with "I sell this". Start with something the viewer recognises: a question, or a situation from their own life. **"You know that feeling, your shop full of lovely things and nobody walks in?"** Then they think: that's me. And they keep watching.

People don't buy because you want to sell something. They buy because they feel understood.""",
  "opdracht": "Go to **Video Ads** and make your first video. Then look at the first seconds: does the opening touch something your customer recognises? If not, change your description and make it again.",
  "link": "/video", "knop": "Go to Video Ads"},
 {"titel": "Don't say what it is, say what it does for them",
  "tekst": """I used to sell cars. Nobody bought a car for the engine. They bought it to drive to the beach with the whole family on Sunday.

Yet online you keep seeing the same thing: lists of what a product is. So many centimetres, so many grams, made of this material. Nobody reads that.

Translate every feature into what it gives the customer. Not "a candle with 40 burning hours", but **"enough for a whole month of cosy evenings"**. Not "waterproof", but "you can simply walk out into the rain with it".

A handy question for this: **"... so that you can ..."** Put it after every feature, and you've found the benefit.""",
  "opdracht": "Go to **Video Ads** and rewrite the description of a product or service: for every feature, say what it gives the customer. Make a new video with it and compare it with the previous one.",
  "link": "/video", "knop": "Go to Video Ads"},
 {"titel": "Remove the objections before they come",
  "tekst": """My golden rule: **selling starts with no.** If someone says yes straight away, you don't need to sell. The craft is in turning that no around.

At the door I could hear an objection and answer it right away. Online the customer can't say anything back. He only thinks it, and then scrolls on. That's why you have to get ahead of the objections.

With almost everything, the same five come back: **it's too expensive, does it work, is it for me, it's too much hassle, and do I know these people?**

The best answer to all five at once is a free trial, or a guarantee. Then you're really saying: I believe in it so much, just try it. If you don't like it, no problem. That takes away the barrier. You don't ask for a big yes, but a small, easy yes.""",
  "opdracht": "Pick the objection your customers have most often. Open **Post it** on a finished video and add one sentence to the text that removes that objection, for example a guarantee, a trial or a customer's experience.",
  "link": "/video", "knop": "Go to your videos"},
 {"titel": "Let people choose between two yeses, then listen",
  "tekst": """Ask "do you want it or not?" and there are two outcomes: yes or no. Ask "do you want the green one or the blue one?" and there are three: green, blue or no. Two out of three are a yes. I call that the **66/33 rule**.

Online it works the same way. Don't put one button against nothing, offer a choice between two yeses: "Start with the monthly plan" or "Take the yearly plan". And give a reason to do it now, because online "later" almost always means "never".

And after that? That's when it really starts. **Listen to your customer and keep your promises.** A happy customer comes back and tells others. Today's aftercare is tomorrow's sales argument.

Also keep checking what works. Which video was watched most, what did people click on? Do more of what works, and learn from what didn't.""",
  "opdracht": "Go to **Video Ads**, open **Post it** on your best video and put it online, with a choice between two yeses in the text. After a week, check how often it was watched, and make your next video with what you learned.",
  "link": "/video", "knop": "Go to Video Ads"},
],
"de": [
 {"titel": "Wissen, für wen Sie es tun",
  "tekst": """Als ich früher von Tür zu Tür ging, wusste ich bei jeder Tür genau, wer dahinter wohnte: eine Familie, eine alte Dame, ein junger Mann, der gerade mit seiner Freundin zusammengezogen war. Jede Tür bekam ihre eigene Geschichte.

Online geht das nicht. Sie stehen nicht vor einer Tür, sondern vor Tausenden gleichzeitig. Wer alle ansprechen will, spricht niemanden an. Darum beginnt Online-Verkauf mit einer Frage:

**Welches Problem löse ich, und wer hat dieses Problem?**

Ein Friseur verkauft keinen Haarschnitt. Er verkauft „wieder gut aussehen für die Feier am Samstag“. Ein Kerzenladen verkauft keine Kerzen, sondern einen gemütlichen Abend zu Hause. Wenn Sie wissen, welches Problem Sie lösen, wissen Sie auch, wer Ihr Kunde ist. Dann wissen Sie, wo er ist, was er liest und was ihn nachts wach hält.

Das ist kein Trick. Das ist einfach gut vorbereitet vor der Tür stehen.""",
  "opdracht": "Gehen Sie zu **Für wen arbeiten Sie?** und lassen Sie das Büro Ihre Website ansehen. Das Büro findet heraus, wer Ihre Kunden sind und welches Problem Sie für sie lösen. Lesen Sie es in Ruhe durch. Stimmt es? Dann haben Sie die Grundlage für alles Weitere.",
  "link": "/klanten", "knop": "Zu Für wen arbeiten Sie?"},
 {"titel": "Die ersten Sekunden sind Ihre Haustür",
  "tekst": """An der Tür hatte ich nur ein paar Sekunden. Ein freundliches Gesicht, ein leichtes Lächeln, nicht zu nah und nicht zu weit weg. In diesen ersten Sekunden entschied jemand, ob er die Tür offen ließ oder schloss.

Online ist es genauso, nur noch schneller. Die ersten Sekunden Ihres Videos sind Ihre Haustür. Wischt jemand weiter, ist die Tür zu.

Beginnen Sie deshalb nie mit „ich verkaufe das“. Beginnen Sie mit etwas, das der Zuschauer wiedererkennt: einer Frage oder einer Situation aus seinem eigenen Leben. **„Kennen Sie das, Ihr Laden ist voller schöner Dinge und niemand kommt herein?“** Dann denkt er: Das bin ich. Und er schaut weiter.

Menschen kaufen nicht, weil Sie etwas verkaufen wollen. Sie kaufen, weil sie sich verstanden fühlen.""",
  "opdracht": "Gehen Sie zu **Video Ads** und erstellen Sie Ihr erstes Video. Schauen Sie sich dann die ersten Sekunden an: Trifft der Anfang etwas, das Ihr Kunde wiedererkennt? Wenn nicht, ändern Sie Ihre Beschreibung und erstellen Sie es noch einmal.",
  "link": "/video", "knop": "Zu Video Ads"},
 {"titel": "Sagen Sie nicht, was es ist, sondern was es bringt",
  "tekst": """Früher habe ich Autos verkauft. Niemand kaufte ein Auto wegen des Motors. Man kaufte es, um am Sonntag mit der ganzen Familie ans Meer zu fahren.

Trotzdem sieht man online immer dasselbe: Listen, was ein Produkt ist. So viele Zentimeter, so viele Gramm, aus diesem Material. Das liest niemand.

Übersetzen Sie jedes Merkmal in das, was es dem Kunden bringt. Nicht „eine Kerze mit 40 Stunden Brenndauer“, sondern **„genug für einen ganzen Monat gemütlicher Abende“**. Nicht „wasserdicht“, sondern „Sie können damit einfach in den Regen gehen“.

Eine praktische Frage dazu: **„… und dadurch können Sie …“** Setzen Sie sie hinter jedes Merkmal, und Sie haben den Vorteil gefunden.""",
  "opdracht": "Gehen Sie zu **Video Ads** und schreiben Sie die Beschreibung eines Produkts oder einer Dienstleistung neu: Sagen Sie bei jedem Merkmal, was es dem Kunden bringt. Erstellen Sie daraus ein neues Video und vergleichen Sie es mit dem vorigen.",
  "link": "/video", "knop": "Zu Video Ads"},
 {"titel": "Räumen Sie Einwände aus, bevor sie kommen",
  "tekst": """Meine goldene Regel: **Verkaufen beginnt beim Nein.** Wenn jemand sofort Ja sagt, müssen Sie nicht verkaufen. Das Handwerk liegt darin, dieses Nein umzudrehen.

An der Tür konnte ich einen Einwand hören und sofort darauf eingehen. Online kann der Kunde nichts erwidern. Er denkt es nur und scrollt weiter. Deshalb müssen Sie den Einwänden zuvorkommen.

Bei fast allem kommen dieselben fünf zurück: **zu teuer, funktioniert das überhaupt, ist das etwas für mich, zu viel Aufwand, und kenne ich diese Leute?**

Die beste Antwort auf alle fünf zugleich ist ein kostenloser Test oder eine Garantie. Damit sagen Sie eigentlich: Ich glaube so sehr daran, probieren Sie es einfach. Gefällt es nicht, ist es kein Problem. So nehmen Sie die Hürde weg. Sie bitten nicht um ein großes Ja, sondern um ein kleines, leichtes Ja.""",
  "opdracht": "Wählen Sie den Einwand, den Ihre Kunden am häufigsten haben. Öffnen Sie bei einem fertigen Video **Veröffentlichen** und fügen Sie dem Text einen Satz hinzu, der diesen Einwand ausräumt, zum Beispiel eine Garantie, einen Test oder die Erfahrung eines Kunden.",
  "link": "/video", "knop": "Zu Ihren Videos"},
 {"titel": "Zwischen zwei Ja wählen lassen, und danach zuhören",
  "tekst": """Fragen Sie „Möchten Sie es oder nicht?“, gibt es zwei Möglichkeiten: Ja oder Nein. Fragen Sie „Möchten Sie das grüne oder das blaue?“, gibt es drei: grün, blau oder nein. Zwei von drei sind ein Ja. Das nenne ich die **66/33-Regel**.

Online funktioniert es genauso. Stellen Sie nicht einen Knopf gegen nichts, sondern bieten Sie eine Wahl zwischen zwei Ja: „Mit dem Monatspaket beginnen“ oder „Das Jahrespaket nehmen“. Und geben Sie einen Grund, es jetzt zu tun, denn online heißt „später“ fast immer „nie“.

Und danach? Dann fängt es eigentlich erst an. **Hören Sie Ihrem Kunden zu und halten Sie Ihre Versprechen.** Ein zufriedener Kunde kommt wieder und erzählt es weiter. Die Nachbetreuung von heute ist das Verkaufsargument von morgen.

Schauen Sie auch immer, was funktioniert. Welches Video wurde am meisten angesehen, worauf haben die Leute geklickt? Machen Sie mehr von dem, was funktioniert, und lernen Sie aus dem, was nichts gebracht hat.""",
  "opdracht": "Gehen Sie zu **Video Ads**, öffnen Sie **Veröffentlichen** bei Ihrem besten Video und stellen Sie es online, mit einer Wahl zwischen zwei Ja im Text. Schauen Sie nach einer Woche, wie oft es angesehen wurde, und machen Sie Ihr nächstes Video mit dem, was Sie gelernt haben.",
  "link": "/video", "knop": "Zu Video Ads"},
],
"fr": [
 {"titel": "Savoir pour qui vous le faites",
  "tekst": """Quand je faisais du porte-à-porte, je savais exactement qui se trouvait derrière chaque porte : une famille, une vieille dame, un jeune homme qui venait d'emménager avec sa copine. Chaque porte avait sa propre histoire.

En ligne, c'est impossible. Vous n'êtes pas devant une porte, vous êtes devant des milliers à la fois. Qui veut parler à tout le monde ne parle à personne. C'est pourquoi vendre en ligne commence par une question :

**Quel problème est-ce que je résous, et qui a ce problème ?**

Un coiffeur ne vend pas une coupe. Il vend « être à nouveau impeccable pour la fête de samedi ». Une boutique de bougies ne vend pas des bougies, mais une soirée chaleureuse à la maison. Quand vous savez quel problème vous résolvez, vous savez aussi qui est votre client. Vous savez alors où il est, ce qu'il lit et ce qui l'empêche de dormir.

Ce n'est pas une astuce. C'est simplement être bien préparé devant la porte.""",
  "opdracht": "Allez dans **Pour qui travaillez-vous ?** et laissez le bureau regarder votre site. Le bureau trouve qui sont vos clients et quel problème vous résolvez pour eux. Lisez-le tranquillement. Ça correspond ? Vous avez alors la base de tout ce qui suit.",
  "link": "/klanten", "knop": "Vers Pour qui travaillez-vous ?"},
 {"titel": "Les premières secondes sont votre porte d'entrée",
  "tekst": """À la porte, je n'avais que quelques secondes. Un visage aimable, un léger sourire, ni trop près ni trop loin. Dans ces premières secondes, la personne décidait de laisser la porte ouverte ou de la fermer.

En ligne, c'est exactement pareil, en plus rapide. Les premières secondes de votre vidéo sont votre porte d'entrée. Si quelqu'un fait défiler, la porte est fermée.

Ne commencez donc jamais par « je vends ceci ». Commencez par quelque chose que le spectateur reconnaît : une question, ou une situation de sa propre vie. **« Vous connaissez ça, une boutique pleine de jolies choses et personne n'entre ? »** Il se dit alors : c'est moi. Et il continue à regarder.

Les gens n'achètent pas parce que vous voulez vendre. Ils achètent parce qu'ils se sentent compris.""",
  "opdracht": "Allez dans **Video Ads** et créez votre première vidéo. Regardez ensuite les premières secondes : l'ouverture touche-t-elle quelque chose que votre client reconnaît ? Sinon, modifiez votre description et recommencez.",
  "link": "/video", "knop": "Vers Video Ads"},
 {"titel": "Ne dites pas ce que c'est, dites ce que ça apporte",
  "tekst": """Autrefois, je vendais des voitures. Personne n'achetait une voiture pour le moteur. On l'achetait pour aller à la mer en famille le dimanche.

Pourtant, en ligne, on voit toujours la même chose : des listes de ce qu'un produit est. Tant de centimètres, tant de grammes, fait de telle matière. Personne ne lit ça.

Traduisez chaque caractéristique en ce qu'elle apporte au client. Pas « une bougie de 40 heures », mais **« de quoi passer un mois entier de soirées chaleureuses »**. Pas « imperméable », mais « vous pouvez sortir sous la pluie sans souci ».

Une question pratique pour cela : **« … et grâce à cela, vous pouvez … »** Ajoutez-la après chaque caractéristique, et vous tenez l'avantage.""",
  "opdracht": "Allez dans **Video Ads** et réécrivez la description d'un produit ou d'un service : pour chaque caractéristique, dites ce qu'elle apporte au client. Faites-en une nouvelle vidéo et comparez-la à la précédente.",
  "link": "/video", "knop": "Vers Video Ads"},
 {"titel": "Levez les objections avant qu'elles arrivent",
  "tekst": """Ma règle d'or : **la vente commence par un non.** Si quelqu'un dit oui tout de suite, pas besoin de vendre. Le métier, c'est de retourner ce non.

À la porte, j'entendais une objection et je pouvais y répondre aussitôt. En ligne, le client ne peut rien répondre. Il le pense, puis il fait défiler. C'est pourquoi il faut devancer les objections.

Pour presque tout, ce sont les mêmes cinq qui reviennent : **c'est trop cher, est-ce que ça marche, est-ce pour moi, c'est trop compliqué, et est-ce que je connais ces gens ?**

La meilleure réponse aux cinq à la fois est un essai gratuit, ou une garantie. Vous dites en fait : j'y crois tellement, essayez donc. Si ça ne vous plaît pas, aucun souci. Vous enlevez ainsi l'obstacle. Vous ne demandez pas un grand oui, mais un petit oui facile.""",
  "opdracht": "Choisissez l'objection la plus fréquente chez vos clients. Ouvrez **Publier** sur une vidéo terminée et ajoutez au texte une phrase qui lève cette objection, par exemple une garantie, un essai ou l'expérience d'un client.",
  "link": "/video", "knop": "Vers vos vidéos"},
 {"titel": "Faites choisir entre deux oui, puis écoutez",
  "tekst": """Demandez « vous le voulez ou non ? » et il y a deux issues : oui ou non. Demandez « vous voulez le vert ou le bleu ? » et il y en a trois : vert, bleu ou non. Deux sur trois sont un oui. J'appelle ça la **règle 66/33**.

En ligne, c'est pareil. Ne mettez pas un bouton face à rien, proposez un choix entre deux oui : « Commencer avec la formule mensuelle » ou « Prendre la formule annuelle ». Et donnez une raison de le faire maintenant, car en ligne « plus tard » veut presque toujours dire « jamais ».

Et après ? C'est là que tout commence vraiment. **Écoutez votre client et tenez vos promesses.** Un client satisfait revient et en parle autour de lui. Le suivi d'aujourd'hui est l'argument de vente de demain.

Regardez aussi toujours ce qui marche. Quelle vidéo a été la plus vue, sur quoi les gens ont-ils cliqué ? Faites plus de ce qui marche, et apprenez de ce qui n'a rien donné.""",
  "opdracht": "Allez dans **Video Ads**, ouvrez **Publier** sur votre meilleure vidéo et mettez-la en ligne, avec un choix entre deux oui dans le texte. Au bout d'une semaine, regardez combien de fois elle a été vue, et faites votre prochaine vidéo avec ce que vous avez appris.",
  "link": "/video", "knop": "Vers Video Ads"},
],
"es": [
 {"titel": "Saber para quién lo haces",
  "tekst": """Cuando iba de puerta en puerta, sabía exactamente quién estaba detrás de cada una: una familia, una señora mayor, un chico joven que acababa de irse a vivir con su novia. Cada puerta tenía su propia historia.

En internet eso no se puede. No estás delante de una puerta, estás delante de miles a la vez. Quien intenta hablar con todos no habla con nadie. Por eso vender en línea empieza con una pregunta:

**¿Qué problema resuelvo, y quién tiene ese problema?**

Un peluquero no vende un corte de pelo. Vende «volver a estar guapo para la fiesta del sábado». Una tienda de velas no vende velas, sino una noche acogedora en casa. Cuando sabes qué problema resuelves, también sabes quién es tu cliente. Entonces sabes dónde está, qué lee y qué le quita el sueño.

No es un truco. Es simplemente estar bien preparado delante de la puerta.""",
  "opdracht": "Ve a **¿Para quién trabajas?** y deja que la oficina mire tu web. La oficina averigua quiénes son tus clientes y qué problema les resuelves. Léelo con calma. ¿Encaja? Entonces tienes la base para todo lo que viene después.",
  "link": "/klanten", "knop": "Ir a ¿Para quién trabajas?"},
 {"titel": "Los primeros segundos son tu puerta de entrada",
  "tekst": """En la puerta solo tenía unos segundos. Una cara amable, una ligera sonrisa, ni demasiado cerca ni demasiado lejos. En esos primeros segundos la persona decidía si dejaba la puerta abierta o la cerraba.

En internet es exactamente igual, pero aún más rápido. Los primeros segundos de tu vídeo son tu puerta de entrada. Si alguien desliza, la puerta está cerrada.

Por eso nunca empieces con «vendo esto». Empieza con algo que el espectador reconozca: una pregunta, o una situación de su propia vida. **«¿Te suena, la tienda llena de cosas bonitas y no entra nadie?»** Entonces piensa: ese soy yo. Y sigue mirando.

La gente no compra porque tú quieras vender. Compra porque se siente comprendida.""",
  "opdracht": "Ve a **Video Ads** y haz tu primer vídeo. Luego mira los primeros segundos: ¿el comienzo toca algo que tu cliente reconoce? Si no, cambia tu descripción y hazlo otra vez.",
  "link": "/video", "knop": "Ir a Video Ads"},
 {"titel": "No digas lo que es, di lo que aporta",
  "tekst": """Antes vendía coches. Nadie compraba un coche por el motor. Lo compraban para ir a la playa con toda la familia el domingo.

Aun así, en internet ves siempre lo mismo: listas de lo que un producto es. Tantos centímetros, tantos gramos, hecho de tal material. Eso no lo lee nadie.

Traduce cada característica a lo que le aporta al cliente. No «una vela de 40 horas», sino **«suficiente para todo un mes de noches acogedoras»**. No «impermeable», sino «puedes salir con ella a la lluvia sin más».

Una pregunta útil para esto: **«… y gracias a eso puedes …»** Ponla detrás de cada característica y tendrás la ventaja.""",
  "opdracht": "Ve a **Video Ads** y reescribe la descripción de un producto o servicio: en cada característica, di lo que le aporta al cliente. Haz con ello un vídeo nuevo y compáralo con el anterior.",
  "link": "/video", "knop": "Ir a Video Ads"},
 {"titel": "Quita las objeciones antes de que lleguen",
  "tekst": """Mi regla de oro: **vender empieza con un no.** Si alguien dice que sí enseguida, no hace falta vender. El oficio está en darle la vuelta a ese no.

En la puerta podía oír una objeción y responderla al momento. En internet el cliente no puede contestar. Solo lo piensa, y sigue deslizando. Por eso tienes que adelantarte a las objeciones.

Con casi todo vuelven las mismas cinco: **es demasiado caro, ¿funciona?, ¿es para mí?, es demasiado lío, y ¿conozco a esta gente?**

La mejor respuesta a las cinco a la vez es una prueba gratis, o una garantía. Así dices en realidad: creo tanto en esto, pruébalo. Si no te gusta, no pasa nada. Con eso quitas la barrera. No pides un gran sí, sino un sí pequeño y fácil.""",
  "opdracht": "Elige la objeción que más tienen tus clientes. Abre **Publicar** en un vídeo terminado y añade al texto una frase que quite esa objeción, por ejemplo una garantía, una prueba o la experiencia de un cliente.",
  "link": "/video", "knop": "Ir a tus vídeos"},
 {"titel": "Deja elegir entre dos síes, y después escucha",
  "tekst": """Si preguntas «¿lo quieres o no?», hay dos resultados: sí o no. Si preguntas «¿quieres el verde o el azul?», hay tres: verde, azul o no. Dos de tres son un sí. A eso lo llamo la **regla 66/33**.

En internet funciona igual. No pongas un botón frente a nada, ofrece una elección entre dos síes: «Empieza con el plan mensual» o «Coge el plan anual». Y da una razón para hacerlo ahora, porque en internet «luego» casi siempre significa «nunca».

¿Y después? Ahí es cuando de verdad empieza. **Escucha a tu cliente y cumple tus promesas.** Un cliente contento vuelve y lo cuenta. La atención de hoy es el argumento de venta de mañana.

Mira también siempre lo que funciona. ¿Qué vídeo se vio más, en qué hizo clic la gente? Haz más de lo que funciona y aprende de lo que no dio nada.""",
  "opdracht": "Ve a **Video Ads**, abre **Publicar** en tu mejor vídeo y súbelo, con una elección entre dos síes en el texto. Al cabo de una semana mira cuántas veces se vio, y haz tu próximo vídeo con lo que has aprendido.",
  "link": "/video", "knop": "Ir a Video Ads"},
],
}

TALEN = ["nl", "en", "de", "fr", "es"]


def ui(key: str, lang: str) -> str:
    i = TALEN.index(lang) if lang in TALEN else 0
    return UI[key][i]


def lessen(lang: str) -> list:
    return LESSEN.get(lang) or LESSEN["nl"]


def opmaak(tekst: str) -> str:
    """Alinea's en **vet** naar veilige HTML."""
    uit = []
    for alinea in [a.strip() for a in tekst.split("\n\n") if a.strip()]:
        a = html.escape(alinea)
        a = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", a)
        uit.append(f"<p>{a}</p>")
    return "".join(uit)


# Wat het kantoor in elke les voor je doet (Marcel, 3 dec 2026: "maak gebruik van het kantoor").
UI["hulp_intro"] = [
    "Je hoeft dit niet allemaal zelf te doen. Ik leer je hoe verkopen werkt, en je kantoor doet het zware werk: het bekijkt je klanten, schrijft je teksten, maakt je filmpjes en helpt je met plaatsen. Jij houdt het overzicht en beslist.",
    "You don't have to do all of this yourself. I'll teach you how selling works, and your office does the heavy lifting: it looks at your customers, writes your texts, makes your videos and helps you post them. You keep the overview and make the decisions.",
    "Sie müssen das nicht alles selbst machen. Ich zeige Ihnen, wie Verkaufen funktioniert, und Ihr Büro erledigt die schwere Arbeit: Es schaut sich Ihre Kunden an, schreibt Ihre Texte, erstellt Ihre Videos und hilft beim Veröffentlichen. Sie behalten den Überblick und entscheiden.",
    "Vous n'avez pas à tout faire vous-même. Je vous apprends comment fonctionne la vente, et votre bureau fait le gros du travail : il étudie vos clients, écrit vos textes, réalise vos vidéos et vous aide à les publier. Vous gardez la vue d'ensemble et vous décidez.",
    "No tienes que hacerlo todo tú. Yo te enseño cómo funciona vender, y tu oficina hace el trabajo pesado: estudia a tus clientes, escribe tus textos, hace tus vídeos y te ayuda a publicarlos. Tú mantienes la visión general y decides.",
]
UI["hulp_kop"] = ["Dit doet je kantoor voor je", "What your office does for you", "Das erledigt Ihr Büro für Sie", "Ce que votre bureau fait pour vous", "Esto lo hace tu oficina por ti"]

HULP = {
"nl": ["Het kantoor bekijkt je website, zoekt uit wie je klanten zijn en welk probleem je voor ze oplost, en zet het voor je op een rij. Jij leest alleen of het klopt.",
       "Het kantoor schrijft de opening en de gesproken tekst, kiest de muziek en maakt het filmpje. Jij kijkt alleen of het je klant raakt.",
       "Het kantoor zet je omschrijving om in een pakkend verhaal en maakt er meteen een nieuw filmpje van. Jij vult alleen in wat je product doet.",
       "Het kantoor schrijft voor elk kanaal een eigen tekst bij je filmpje. Jij zet er alleen die ene zin bij die het bezwaar wegneemt.",
       "Het kantoor maakt de teksten voor Instagram, TikTok en YouTube klaar en zet je filmpje klaar om te delen. Jij plaatst het en kijkt wat het doet."],
"en": ["The office looks at your website, works out who your customers are and which problem you solve for them, and lays it out for you. You just check whether it's right.",
       "The office writes the opening and the voice-over, picks the music and makes the video. You just check whether it touches your customer.",
       "The office turns your description into a catchy story and makes a new video with it right away. You just fill in what your product does.",
       "The office writes its own text for every channel with your video. You just add that one sentence that removes the objection.",
       "The office prepares the texts for Instagram, TikTok and YouTube and gets your video ready to share. You post it and watch what it does."],
"de": ["Das Büro schaut sich Ihre Website an, findet heraus, wer Ihre Kunden sind und welches Problem Sie für sie lösen, und stellt es für Sie zusammen. Sie prüfen nur, ob es stimmt.",
       "Das Büro schreibt den Anfang und den gesprochenen Text, wählt die Musik und erstellt das Video. Sie schauen nur, ob es Ihren Kunden anspricht.",
       "Das Büro macht aus Ihrer Beschreibung eine packende Geschichte und erstellt daraus sofort ein neues Video. Sie tragen nur ein, was Ihr Produkt kann.",
       "Das Büro schreibt für jeden Kanal einen eigenen Text zu Ihrem Video. Sie fügen nur den einen Satz hinzu, der den Einwand ausräumt.",
       "Das Büro bereitet die Texte für Instagram, TikTok und YouTube vor und macht Ihr Video bereit zum Teilen. Sie veröffentlichen es und schauen, was es bewirkt."],
"fr": ["Le bureau regarde votre site, trouve qui sont vos clients et quel problème vous résolvez pour eux, et vous le résume. Vous vérifiez seulement que c'est juste.",
       "Le bureau écrit l'ouverture et le texte parlé, choisit la musique et réalise la vidéo. Vous regardez seulement si elle touche votre client.",
       "Le bureau transforme votre description en une histoire accrocheuse et en fait tout de suite une nouvelle vidéo. Vous indiquez seulement ce que fait votre produit.",
       "Le bureau écrit un texte propre à chaque réseau pour votre vidéo. Vous ajoutez seulement la phrase qui lève l'objection.",
       "Le bureau prépare les textes pour Instagram, TikTok et YouTube et prépare votre vidéo au partage. Vous la publiez et regardez ce qu'elle donne."],
"es": ["La oficina mira tu web, averigua quiénes son tus clientes y qué problema les resuelves, y te lo ordena. Tú solo compruebas que está bien.",
       "La oficina escribe el comienzo y el texto hablado, elige la música y hace el vídeo. Tú solo miras si llega a tu cliente.",
       "La oficina convierte tu descripción en una historia atractiva y hace enseguida un vídeo nuevo con ella. Tú solo pones lo que hace tu producto.",
       "La oficina escribe un texto propio para cada canal con tu vídeo. Tú solo añades esa frase que quita la objeción.",
       "La oficina prepara los textos para Instagram, TikTok y YouTube y deja tu vídeo listo para compartir. Tú lo publicas y miras qué resultado da."],
}
for _t in TALEN:
    for _i, _l in enumerate(LESSEN[_t]):
        _l["hulp"] = HULP[_t][_i]
