from gpiozero import OutputDevice

# ==========================================
# KONFIGURASI PIN GPIO (Nomor BCM)
# Sesuaikan jumlah channel dan nomor pin GPIO di sini
# ==========================================
RELAY_PINS = {
    "1": 17,  # Relay 1 -> GPIO 17 (Pin fisik 11)
    "2": 27,  # Relay 2 -> GPIO 27 (Pin fisik 13)
    "3": 22,  # Relay 3 -> GPIO 22 (Pin fisik 15)
    "4": 23,  # Relay 4 -> GPIO 23 (Pin fisik 16)
}

# False = Active-LOW (umum pada modul relay biru/optocoupler, aktif saat sinyal 0V)
# True  = Active-HIGH (aktif saat sinyal 3.3V)
ACTIVE_HIGH = False

# Inisialisasi semua relay dalam kondisi mati (OFF) saat mulai
relays = {
    key: OutputDevice(pin, active_high=ACTIVE_HIGH, initial_value=False)
    for key, pin in RELAY_PINS.items()
}


def tampilkan_status():
    print("\n=== KONTROL RELAY INDIVIDUAL ===")
    for key, dev in relays.items():
        status = "ON  (NYALA)" if dev.value else "OFF (MATI)"
        print(f"  [{key}] Relay {key} (GPIO {RELAY_PINS[key]}): {status}")
    print("  [0] Matikan SEMUA relay")
    print("  [q] Keluar program")


try:
    while True:
        tampilkan_status()
        pilihan = (
            input("\nPilih nomor relay untuk ON/OFF (1-4 / 0 / q): ")
            .strip()
            .lower()
        )

        if pilihan in relays:
            relays[pilihan].toggle()
            kondisi = "ON" if relays[pilihan].value else "OFF"
            print(f"-> Relay {pilihan} diubah menjadi {kondisi}")
        elif pilihan == "0":
            for dev in relays.values():
                dev.off()
            print("-> Semua relay dimatikan.")
        elif pilihan == "q":
            print("Keluar dan mematikan semua relay...")
            break
        else:
            print("Input tidak valid. Masukkan angka relay, 0, atau q.")

except KeyboardInterrupt:
    print("\nProgram dihentikan.")

finally:
    for dev in relays.values():
        dev.off()
        dev.close()
    print("Semua pin GPIO sudah aman dalam kondisi OFF.")
