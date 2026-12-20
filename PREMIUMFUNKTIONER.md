# Licens och premiumfunktioner

SEM:s grundfunktioner är kostnadsfria. De optimerar batteriladdningen utifrån elpriset.

## Premiumfunktioner

Följande funktioner kräver en giltig licens:

- **Smart batterianvändning:** Batteriets laddning och användning anpassas efter elpris och energimönster.
- **Batteriets viloläge:** Batteriet kan vila vid mycket låga elpriser för att minska onödigt slitage.
- **Optimerad solelsexport:** Exporten kan begränsas när elpriset är noll eller negativt.
- **Försäljning vid pristoppar:** Batteriöverskott kan säljas när elpriset är lönsamt.
- **Smart elbilsladdning:** Funktioner för skydd av batteriet samt automatisk styrning av laddning med Wallbox, Easee och Zaptec.

SEM hanterar 19 premiumautomationer. När ingen giltig licens är aktiv stänger licenshanteringen av dessa automationer. När en giltig licens åter blir aktiv återställs de automationer som SEM själv har stängt av.

## Licens och pris

- **Årslicens:** 399 kr per år.
- **Provperiod:** Nya användare kan prova premiumfunktionerna kostnadsfritt i 30 dagar.

För att ansöka om en licenskod öppnar du SEM-dashboarden och väljer **Mitt system → Köp användarkod**. Fyll i namn och e-postadress och tryck på **Ansök**. Din ansökan tas emot och hanteras manuellt. Du får därefter återkoppling via e-post.

## Licensvalidering

SEM kontrollerar licenskoden mot licensservern via HTTPS:

`https://sem-license-api.henrik-akerlund86.workers.dev/validate`

Valideringsanropet skickar den angivna licenskoden i ett JSON-fält med namnet `code`.

Licenskoden skickas till licensservern:
- När en ny eller ändrad licenskod registreras.
- Vid uppstart om licenskoden inte har kontrollerats under den aktuella lokala kalenderdagen, eller om en tidigare kontroll avbröts.
- Vid den dagliga uppdateringen vid lokal midnatt, om ingen kontroll redan har gjorts den dagen.

Utöver detta verifierar SEM den sparade, signerade licenstoken lokalt en gång i timmen. Den kontrollen gör inget API-anrop.

Om ingen giltig licens kan verifieras är premiumautomationerna avstängda. När licensen åter är giltig återställer SEM de premiumautomationer som SEM tidigare har stängt av.

## Personuppgifter vid licensansökan

När du själv skickar in en licensansökan från SEM-dashboarden skickas ditt namn och din e-postadress via HTTPS till en Cloudflare Worker:

`https://sem-applications.henrik-akerlund86.workers.dev/`

Cloudflare Workern vidarebefordrar uppgifterna till en privat Telegram-chatt där ansökningarna tas emot för manuell hantering. Uppgifterna används för att hantera licensansökan och för att kunna återkomma till dig via e-post. Överföringen sker endast när du själv väljer att skicka in en ansökan. Den används inte vid den automatiska licensvalideringen.
