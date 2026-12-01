"""NIF/CIF del negocio: una sola normalización y validación para el alta, los datos fiscales y las claves por NIF
(uso del mes, escaneos, prueba de Pro). DNI (8 cifras + letra), NIE (X/Y/Z + 7 cifras + letra) y CIF (letra + 7 cifras +
cifra o letra de control): mayúsculas, sin espacios, guiones ni puntos y sin el prefijo ES."""
from core.motor import limpia, nif_valido


def normalizar(x) -> str:
    return limpia(x)


def valido(x) -> bool:
    return nif_valido(normalizar(x))
