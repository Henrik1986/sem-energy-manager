## Huawei – Viktigt att tänka på

### 1. Aktivera **Rated Capacity**
Systemet använder sensorn **Rated Capacity**. Säkerställ att denna är aktiverad i Huawei integrationen innan du installerar SEM. 

Gör så här för varje batterienhet:

1. Öppna **Inställningar → Enheter och tjänster → Huawei Solar**.
2. Öppna batterienheten som heter **Batteries** eller **Connected energy storage**.
3. Aktivera entiteten **Rated Capacity**.
4. Kontrollera att sensorn visar batteriets nominella kapacitet i Wh.

2. Har du en anläggning med flera växelriktare och batteriet i Huaewi integrationen måste satta värden mellan dem bara identiska för att integrationen ska kunna läsa av dem. Är värdena inte identiska visas ett felmeddelande i integrationen. 


### 2. Flera växelriktare i Huawei integrationen
Om du har mer än en växelriktare och dessa är individuellt integrerade (kaskad kopplade) i systemet måste växelriktarna och batterierna ha samma värde. Skulle värdena skilja mellan växelriktarna och/eller batterierna varnar SEM dels i loggen, men även i en sensor i integrationen. För att åtgärda felet justerar du så att värdena mellan växelriktarna och batterierna är samma. Har du en installation där batterierna och växelriktarna ligger tillsammans i Huawei integrationen kan du bortse från detta. 
