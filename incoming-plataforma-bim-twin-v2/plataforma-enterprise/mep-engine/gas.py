"""Red de gas: caudal por aparatos, tubería CSST/negro por longitud desarrollada."""
APPLIANCE_BTU = {"estufa": 65000, "calentador_tanque": 40000, "calentador_instantaneo": 142800}

def total_btuh(appliances: list[str]) -> int:
    return sum(APPLIANCE_BTU[a] for a in appliances)

def gas_pipe_diameter(total_ft3h: float, length_ft: float) -> str:
    """Método de longitud mayor (IFGC/NFPA 54 Cap. 6), tabla sch 40 simplificada."""
    cfh = total_ft3h * 1.10  # factor simultaneidad conservador
    table = [(10, 165, "1/2"), (20, 105, "3/4"), (40, 77, "3/4"),
             (60, 62, "3/4"), (80, 52, "1"), (100, 46, "1")]
    for L, cap, dia in table:
        if length_ft <= L and cfh <= cap:
            return dia
    return "1-1/4"
