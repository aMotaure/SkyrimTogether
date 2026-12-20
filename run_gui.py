"""Lanzar la GUI del Skyrim Together Visual Pack Launcher."""
import multiprocessing

if __name__ == "__main__":
    # undetected_chromedriver usa multiprocessing: sin esto el exe se relanza entero
    multiprocessing.freeze_support()
    from skyrim_pack_launcher.gui import main
    main()
