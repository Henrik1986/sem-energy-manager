# Huawei – kontrollera före installation av SEM

1. Om du använder Huawei Solar ska sensorn **Rated Capacity** vara aktiverad i Home Assistant innan SEM installeras.

Gör så här för varje batterienhet:

1. Öppna **Inställningar → Enheter och tjänster → Huawei Solar**.
2. Öppna batterienheten som heter **Batteries** eller **Connected energy storage**.
3. Aktivera entiteten **Rated Capacity**.
4. Kontrollera att sensorn visar batteriets nominella kapacitet i Wh.

2. Har du en anläggning med flera växelriktare och batteriet i Huaewi integrationen måste satta värden mellan dem bara identiska för att integrationen ska kunna läsa av dem. Är värdena inte identiska visas ett felmeddelande i integrationen. 
