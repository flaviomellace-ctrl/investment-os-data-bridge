"""Versione per la web app di un numero de Il Margine.

Uso: python src/margine_webbuild.py <numero.html> <numero> <uscita.html>

Parte dal file HTML completo del numero (quello per WhatsApp) e toglie tutto
cio' che non serve al lettore e che racconterebbe come e' fatto il numero:
meta e codice della piattaforma di pubblicazione, prezzo in tempo reale,
indirizzo della pagina di anteprima, commenti tecnici, gruppi interni
dell'osservatorio. I link di condivisione puntano al sito che mostra il numero
(origine della pagina contenitore + /n/<numero>).
Alla fine controlla che non resti nessuna stringa vietata: se ne trova una,
esce con errore e non scrive il file.
"""
import re
import sys

ARTIFACT_RE = r"https://claude\.ai/artifact/[A-Za-z0-9]+"
FORBIDDEN = [
    r"claude", r"anthropic\.com/", r"artifact", r"\bfmp\b", r"\bmcp\b",
    r"investment os", r"il radar", r"note interne", r"docs\.google\.com",
    r"1l2hcp8y", r"@gmail", r"githubusercontent", r"github\.com/flaviomellace",
    r"apikey", r"api_key", r"service_role", r"\bsk-[a-z0-9_-]{12,}",
    r"anteprima", r"eisman", r"podcast", r"supabase", r"vercel",
]


def build(src: str, numero: str) -> str:
    s = src
    # meta della piattaforma di pubblicazione
    s = re.sub(r'<meta name="claude:[^"]*"[^>]*>\s*', "", s)
    # indirizzo di base dei link: sito che contiene il numero
    base_js = (
        "<script>(function(){var b;try{var r=document.referrer;"
        "if(r&&window.top!==window.self){b=new URL(r).origin+\"/n/%s\"}}catch(e){}"
        "if(!b){b=location.href.split(\"#\")[0]}window.MBASE=b})();</script>\n" % numero
    )
    s = s.replace("<body>", "<body>\n" + base_js, 1)
    s, n1 = re.subn(r'var BASE="' + ARTIFACT_RE + '";', "var BASE=window.MBASE;", s)
    s, n2 = re.subn(r"Leggi tutto: " + ARTIFACT_RE, 'Leggi tutto: "+window.MBASE+"', s)
    if n1 != 1 or n2 != 1:
        raise SystemExit(f"indirizzo di base non trovato (BASE {n1}, riassunto {n2})")
    # prezzo in tempo reale (funziona solo nella pagina di anteprima)
    s, n3 = re.subn(r"function live\(s\)\{.*?\.catch\(function\(\)\{\}\)\}",
                    "function live(s){}", s, count=1, flags=re.S)
    s, n4 = re.subn(r"if\(window\.claude&&window\.claude\.use\)\{.*?\.catch\(function\(\)\{\}\)\}\n?",
                    "", s, count=1, flags=re.S)
    if n3 != 1 or n4 != 1:
        raise SystemExit(f"codice del prezzo in tempo reale non trovato ({n3}, {n4})")
    s = re.sub(r"\bmcp=null,", "", s)
    s = re.sub(r"\bfmp\b", "ls", s)
    # gruppo interno dell'osservatorio
    s = s.replace('"Il radar"', '"Altri titoli USA"')
    # commenti tecnici negli script e negli stili (solo quelli su una riga)
    s = re.sub(r"/\*[^*\n]{0,80}\*/", "", s)
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    # commenti di riga negli script (solo righe che iniziano con //)
    s = re.sub(r"(?m)^[ \t]*//[^\n]*\n", "", s)
    return s


def check(s: str) -> list:
    low = s.lower()
    found = []
    for f in FORBIDDEN:
        for m in re.finditer(f, low):
            i = m.start()
            ctx = low[max(0, i - 40): i + 40].replace("\n", " ")
            found.append((f, ctx))
    return found


def main():
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    src = open(sys.argv[1], encoding="utf-8").read()
    out = build(src, sys.argv[2])
    bad = check(out)
    if bad:
        for f, ctx in bad[:20]:
            print(f"VIETATO {f!r}: ...{ctx}...")
        raise SystemExit(f"{len(bad)} occorrenze vietate: file non scritto")
    open(sys.argv[3], "w", encoding="utf-8").write(out)
    print(f"ok: {sys.argv[3]} ({len(out.encode('utf-8'))} byte)")


if __name__ == "__main__":
    main()
