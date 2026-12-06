# SzychTech EMS - przykładowe konfiguracje

## 1. Symulacja: dom z fotowoltaiką, magazynem i ładowarką EV

Kreator: *Źródło danych: Symulacja*, nazwa "Dom". Wartości, od których warto
zacząć (to także domyślne):

| Pole | Wartość |
|---|---|
| Moc szczytowa PV | 6 kW |
| Bazowe zużycie domu | 0,5 kW |
| Pojemność baterii | 10 kWh |
| Początkowy, minimalny, maksymalny stan naładowania | 50 %, 10 %, 95 % |
| Moc ładowania i rozładowania | 5 kW i 5 kW |
| Sprawność | 95 % |
| Limit poboru z sieci | 11 kW (3 x 16 A) |
| Moc ładowarki EV | 7,4 kW |
| Cena zakupu, cena sprzedaży | 0,95 i 0,30 |

Dom bez magazynu i bez samochodu: pojemność baterii 0 i moc ładowarki 0.

Jak to wypróbować:

1. Zostaw tryb *Tylko monitorowanie*. Obejrzyj pulpit przepływów energii i
   uzasadnienia rekomendacji.
2. Zmień strategię na *Minimalizacja kosztów* i sprawdź, co EMS zaleca w nocy
   (tania taryfa) i wieczorem (drogi szczyt).
3. Wybierz *Sterowanie symulowane*. Komendy z planu zaczną sterować wirtualnym
   magazynem, a w czujniku **Stan sterowania** zobaczysz każdą komendę z
   uzasadnieniem. Przełącznik **Zatrzymaj EMS** zatrzymuje to od razu.

## 2. Istniejące encje: falownik hybrydowy z magazynem

Przykład mapowania. Nazwy encji u Ciebie będą inne, wskaż własne:

| Pole kreatora | Przykładowa encja | Uwaga |
|---|---|---|
| Moc produkcji PV | `sensor.inverter_pv_power` | W albo kW |
| Moc zużycia domu | `sensor.inverter_load_power` | bez ładowarki EV |
| Moc sieci | `sensor.grid_meter_power` | jeśli licznik pokazuje oddawanie jako dodatnie, zaznacz odwrócenie znaku |
| Moc baterii | `sensor.inverter_battery_power` | jeśli rozładowanie jest dodatnie, zaznacz odwrócenie znaku |
| Stan naładowania | `sensor.inverter_battery_soc` | procenty |
| Moc ładowarki EV | `sensor.wallbox_power` | opcjonalnie |
| Cena zakupu | `sensor.energy_price_import` | wymagana dla strategii kosztowych |

Krok "Instalacja": pojemność baterii (na przykład 10 kWh), minimalny i
maksymalny stan naładowania zgodny z ustawieniami falownika, moc ładowania i
rozładowania z karty katalogowej oraz limit przyłącza z umowy.

Sprawdź po konfiguracji: status ma być **OK**. Jeśli jest **Ograniczone
działanie**, atrybut `data_issues` czujnika statusu wskaże czujnik i powód.

## 3. Pulpit jako pulpit YAML (do pracy deweloperskiej)

Plik `config/configuration.yaml` w repozytorium pokazuje cały zestaw:

```yaml
lovelace:
  dashboards:
    szychtech-energy:
      mode: yaml
      title: Przepływy energii
      icon: mdi:transmission-tower
      show_in_sidebar: true
      filename: dashboards/szychtech_energy_flow.yaml

frontend:
  themes: !include_dir_merge_named themes
```

Zawartość pliku `dashboards/szychtech_energy_flow.yaml` pochodzi z usługi
**SzychTech EMS: Export dashboard** albo ze skryptu:

```bash
python scripts/make_dashboard.py --config /config --out dashboards/szychtech_energy_flow.yaml
```

Gotowy przykład dla instalacji "Dom": [dashboard_example.yaml](dashboard_example.yaml).

## 4. Przykład profilu urządzenia (dla programistów)

Poniższy fragment pokazuje **strukturę** profilu Modbus i MQTT. Adresy,
tematy i skale są **wymyślone** i nie pasują do żadnego prawdziwego
urządzenia. Nie używaj ich na sprzęcie. Profile prawdziwych urządzeń muszą
pochodzić z ich dokumentacji. Z poziomu interfejsu profilu nie da się jeszcze
wybrać; to szkielet pod przyszłe wydania.

```python
from custom_components.szychtech_ems.engine.adapters import (
    DataType,
    ModbusAdapter,
    ModbusProfile,
    MqttAdapter,
    MqttProfile,
    MqttSetPoint,
    Register,
    RegisterWrite,
    WordOrder,
)

# Modbus: moc baterii w krokach 10 W, ze znakiem, dozwolone -5 kW do +5 kW.
remote_mode = Register(address=100, data_type=DataType.UINT16)
modbus_profile = ModbusProfile(
    name="przykładowy falownik (adresy wymyślone)",
    unit_id=1,
    battery_power=Register(
        address=200,
        data_type=DataType.INT32,
        word_order=WordOrder.LITTLE,
        scale=10,
        min_value=-5000,
        max_value=5000,
    ),
    enable=(RegisterWrite(register=remote_mode, value=1),),  # włącz sterowanie zdalne
    release=(RegisterWrite(register=remote_mode, value=0),),  # oddaj urządzeniu
)
# adapter = ModbusAdapter(modbus_profile, transport)  # transport: klient TCP lub RTU

# MQTT: moc baterii jako tekst, odwrócony znak, oddanie sterowania przez temat trybu.
mqtt_profile = MqttProfile(
    name="przykładowy sterownik (tematy wymyślone)",
    battery_power=MqttSetPoint(
        topic="dom/magazyn/moc/set",
        invert_sign=True,
        min_value=-5000,
        max_value=5000,
    ),
    release_topic="dom/magazyn/tryb/set",
    release_payload="auto",
)
# adapter = MqttAdapter(mqtt_profile, publisher)  # publisher: klient MQTT
```
