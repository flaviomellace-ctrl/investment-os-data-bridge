# Modelli de Il Margine

`il_margine_v4.html` è il modello del formato v4.1 (playbook v4.1 del 12/12/2026, uscita settimanale il sabato): struttura, stili e script
(apertura con "In questo numero capirai", Il punto a sei domande, Le altre notizie con "Perché conta" e
"Da guardare", Capire interattivo, mercati, Piazza Affari e osservatorio, agenda, Perché esiste Il Margine,
Come lavoriamo, Iscriviti, Chi scrive, condivisione su WhatsApp, Telegram, LinkedIn, Facebook, X, email e link).

Contiene come esempio i testi del numero preparato per il 10/12/2026: a ogni numero si sostituiscono
testi, fonti e note a margine, e i blocchi DATA, RET ed EXT con `python src/margine_embed.py <pagina>`.

v4.1 (12/12/2026): fascia "Strategia Indipendente" in testa con il confronto in euro con S&P 500, MSCI World e FTSE MIB
(oggetto `STRAT` nello script `/*STRAT-V41*/`, da compilare a ogni numero dal foglio Movimenti); "Capire" con la
calcolatrice fissa dell'interesse composto più "Il concetto della settimana"; testi per l'uscita del sabato; link
esterni con `noopener noreferrer`; apertura diretta delle sezioni dai link con ancora (`/*LINKS-V41*/`).
