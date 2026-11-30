# Smart Energy Manager (SEM)
Ett kraftfullt HACS-paket för Home Assistant som optimerar din energianläggning med solceller och batteri – helt automatiskt. Systemet analyserar elpriser, batteriets status och solprognoser i realtid för att maximera egenanvändning och lönsamhet, utan manuell styrning.

<img width="1573" height="877" alt="Skärmbild 2026-06-16 211824" src="https://github.com/user-attachments/assets/9c6cc339-61f4-4ff6-99d1-4d24b8e47e08" />

## Funktioner

- Optimerar laddning och urladdning baserat på elpris, solprognos och behov
- Säljer överskottsel när det är som mest lönsamt
- Laddar batteriet när elen är billig – med hänsyn till batteriets livslängd
- Begränsar export vid negativa elpriser
- Förhindrar att elbilen laddas från batteriet
- Stöd för AI-analys som förbättrar styrning och beslut över tid

Designat för att ge högre självförsörjning, bättre ekonomi och full kontroll över din energianläggning.

## Viktigt innan du börjar installationen
Din anläggning måste vara integrerad med Home Assistant. 

Anläggningar med fullt stöd
- Huawei – https://github.com/wlcrs/huawei_solar [[Läs mer här](huawei.md)]

Nedanstående anläggningar är kopplade, men ännu inte fullt testade. 
- Solax - https://github.com/wills106/homeassistant-solax-modbus
- Solis - https://github.com/wills106/homeassistant-solax-modbus

## Installation

1. Installera **Smart Energy Manager (SEM)** via marketplace.
2. Lägg till SEM under **Inställningar → Enheter och tjänster → Lägg till integration**.
3. Följ installationsflödet. Det kontrollerar att Nordpool, nödvändiga frontend-kort och SMHI finns tillgängliga och visar därefter YAML-konfigurationen som ska aktiveras.
4. Installationen startar om Home Assistant

## Kom igång efter installationen

När Home Assistant har startat om:

1. Öppna dashboarden **Energisystem** via sidomenyn i Home Assistant.
2. På dashboardens hemvy klickar du på ikonen **Mitt system** i den övre raden.
3. Klicka på **Konfigurera** och följ anvisningarna för att färdigställa systemets inställningar.

## Uppdateringar

Integrationen, YAML-paketen, skripten och dashboarden levereras tillsammans i varje ny release. Starta alltid om Home Assistant efter uppdateringen så att de nya filerna läses in.

## Premiumfunktioner

SEM:s grundfunktioner är kostnadsfria och optimerar batteriladdningen utifrån elpriset. Information om premiumfunktioner, licenspris, licensvalidering och hantering av personuppgifter finns i [Licens och premiumfunktioner](PREMIUMFUNKTIONER.md).

### Ansök om licenskod

Öppna SEM-dashboarden och välj **Mitt system → Köp användarkod**. Fyll i namn och e-postadress och tryck på **Ansök**. Du får därefter vidare instruktioner via e-post.

## ⚠️Befintliga installationer

Om du uppdaterar från det gamla systemet (v.7.7.0 eller nyare) behöver du först ändra sökvägarna i `configuration.yaml` så att de gamla filerna inte längre läses in.

1. Ersätt den gamla paketsökvägen: `!include_dir_named packages`.
   Om du flera paket i mappen packages behöver du manuellt ta bort mappen sem. 

```yaml
homeassistant:
  packages: !include_dir_named custom_components/sem/resources/packages/sem
```
Om ett `homeassistant:`-block redan finns ska du lägga till `packages:` under det befintliga blocket, inte skapa ett till.

2. Ersätt den gamla dashboard-sökvägen: `filename: dashboards/admin_view.yaml`.

```yaml
lovelace:
  mode: storage
  dashboards:
    smart-energy-system:
      mode: yaml
      title: Energisystem
      icon: mdi:dots-circle
      show_in_sidebar: true
      filename: custom_components/sem/resources/dashboards/admin_view.yaml
```

Det är viktigt att först ta bort de gamla länkarna. Annars riskerar Home Assistant att läsa in både de gamla och nya paketfilerna parallellt. 
Ladda ner en säkerhetskopiering av din Home Assistant innan du göra flytten till integrationen. 

##
(*) Licensnyckel kostar 399 kr/år. Du får alltid en gratis provperiod på 30 dagar. 

(**) När du själv skickar in en licensansökan skickas ditt namn och din e-postadress via HTTPS till Pipedream, på adressen eoykr1nhqqhtmm5.m.pipedream.net. Uppgifterna används för att ta emot och hantera licensansökan samt för att kunna återkomma till dig via e-post. Denna överföring sker endast när du själv väljer att skicka in en ansökan. Den används inte vid den automatiska kontrollen av din licens.
