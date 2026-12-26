package eu.housecontrol.app

import org.json.JSONArray
import org.json.JSONObject
import java.util.Locale

/**
 * What the car shows, made from the backend's overview: folders (rooms, lights, vacuum cleaner) and commands. No Android
 * classes here. Ids: "root", "rooms", "room|<id>", "lights", "vacuums", "vacuum|<id>"; a command is
 * "do|<room, light or vacuum>|<id>|<what>".
 */
object CarMenu {
    const val ROOT = "root"
    const val ROOMS = "rooms"
    const val LIGHTS = "lights"
    const val VACUUMS = "vacuums"
    const val STEP = 1.0
    private val MODES = mapOf("auto" to "Auto", "cool" to "Chlazení", "heat" to "Topení", "dry" to "Odvlhčení", "fan_only" to "Ventilátor")

    /** folder = opens a list, otherwise a tap sends the command in id; icon is the name of a drawable without "car_". */
    data class Item(val id: String, val title: String, val subtitle: String, val icon: String, val folder: Boolean = false)

    /** One command for the backend: POST path with body. */
    data class Command(val path: String, val body: JSONObject)

    fun children(ov: JSONObject, id: String): List<Item> {
        val p = id.split("|")
        return when {
            id == ROOT -> listOfNotNull(
                Item(ROOMS, "Místnosti", "", "room", true).takeIf { rooms(ov).isNotEmpty() },
                Item(LIGHTS, "Světla", "", "light", true).takeIf { lights(ov).isNotEmpty() },
                Item(VACUUMS, "Vysavač", "", "vacuum", true).takeIf { vacuums(ov).isNotEmpty() },
            )
            id == ROOMS -> rooms(ov).map { r ->
                val t = roomTemp(r)
                Item("room|${r.getString("id")}", r.optString("name") + (if (t != null) "  ${degrees(t, 1)}" else ""), roomState(r), "room", true)
            }
            id == LIGHTS -> lights(ov).map { Item("do|light|${it.getString("id")}|toggle", it.optString("name"), lightState(it), "light") }
            id == VACUUMS -> vacuums(ov).let { v ->
                if (v.size == 1) commands(ov, "vacuum", v[0].getString("id"))
                else v.map { Item("vacuum|${it.getString("id")}", it.optString("name"), vacuumState(it), "vacuum", true) }
            }
            p.size == 2 -> commands(ov, p[0], p[1])
            else -> emptyList()
        }
    }

    /** What can be done with one thing; also the buttons on the screen after a tap. */
    fun commands(ov: JSONObject, kind: String, id: String): List<Item> {
        val x = find(ov, kind, id) ?: return emptyList()
        fun item(what: String, title: String, subtitle: String, icon: String) = Item("do|$kind|$id|$what", title, subtitle, icon)
        val state = state(kind, x)
        return when (kind) {
            "room" -> if (!controllable(x)) emptyList() else listOf(
                if (roomOn(x)) item("off", "Vypnout", state, "power") else item("on", "Zapnout", state, "power"),
                item("down", "Ubrat stupeň", target(x)?.let { "Nastaveno ${degrees(it)}" } ?: "", "minus"),
                item("up", "Přidat stupeň", target(x)?.let { "Nastaveno ${degrees(it)}" } ?: "", "plus"),
            )
            "light" -> listOf(item("toggle", if (x.optBoolean("on")) "Zhasnout" else "Rozsvítit", state, "power"))
            "vacuum" -> listOf(
                item("start", "Spustit", state, "play"),
                item("pause", "Pozastavit", state, "pause"),
                item("dock", "Do doku", state, "dock"),
            )
            else -> emptyList()
        }
    }

    /** Null = nothing to send (the thing is gone, or the temperature is already at its limit). */
    fun command(ov: JSONObject, kind: String, id: String, what: String): Command? {
        val x = find(ov, kind, id) ?: return null
        val path = { group: String -> "/api/$group/${java.net.URLEncoder.encode(id, "UTF-8")}/control" }
        return when (kind) {
            "room" -> when (what) {
                "on", "off" -> Command(path("rooms"), JSONObject().put("power", what == "on"))
                "up", "down" -> {
                    val now = target(x) ?: 22.0
                    val next = (now + if (what == "up") STEP else -STEP).coerceIn(16.0, 30.0)
                    if (next == now && target(x) != null) null else Command(path("rooms"), JSONObject().put("target", next))
                }
                else -> null
            }
            "light" -> Command(path("light-tiles"), JSONObject().put("on", !x.optBoolean("on")))
            "vacuum" -> if (what in listOf("start", "pause", "dock")) Command(path("vacuums"), JSONObject().put("action", what)) else null
            else -> null
        }
    }

    fun name(ov: JSONObject, kind: String, id: String): String = find(ov, kind, id)?.optString("name") ?: ""

    fun state(ov: JSONObject, kind: String, id: String): String = find(ov, kind, id)?.let { state(kind, it) } ?: ""

    private fun state(kind: String, x: JSONObject): String = when (kind) {
        "room" -> roomState(x)
        "light" -> lightState(x)
        else -> vacuumState(x)
    }

    private fun find(ov: JSONObject, kind: String, id: String): JSONObject? =
        list(ov, when (kind) { "room" -> "rooms"; "light" -> "light_tiles"; else -> "vacuums" }).firstOrNull { it.optString("id") == id }

    private fun rooms(ov: JSONObject) = shown(ov, "rooms", "room")
    private fun lights(ov: JSONObject) = shown(ov, "light_tiles", "light")
    private fun vacuums(ov: JSONObject) = shown(ov, "vacuums", "vacuum")

    /** The same tiles in the same order as on the user's main page, without the hidden ones. */
    private fun shown(ov: JSONObject, key: String, prefix: String): List<JSONObject> {
        val ui = ov.optJSONObject("ui")
        val hidden = strings(ui?.optJSONArray("hidden_tiles"))
        val order = strings(ui?.optJSONArray("tile_order"))
        return list(ov, key).filter { "$prefix:${it.optString("id")}" !in hidden }
            .sortedBy { order.indexOf("$prefix:${it.optString("id")}").let { i -> if (i < 0) Int.MAX_VALUE else i } }
    }

    private fun list(ov: JSONObject, key: String): List<JSONObject> =
        ov.optJSONArray(key)?.let { a -> (0 until a.length()).mapNotNull { a.optJSONObject(it) } } ?: emptyList()

    private fun strings(a: JSONArray?): List<String> = a?.let { x -> (0 until x.length()).map { x.optString(it) } } ?: emptyList()

    private fun num(o: JSONObject?, key: String): Double? = o?.optDouble(key, Double.NaN)?.takeIf { !it.isNaN() }

    private fun degrees(v: Double, digits: Int = if (v % 1.0 == 0.0) 0 else 1): String = String.format(Locale("cs"), "%.${digits}f°", v)

    // --- rooms (the same rules as in the web UI) ---
    private fun ac(r: JSONObject): JSONObject? = r.optJSONObject("ac_state")

    private fun controllable(r: JSONObject) = ac(r) != null || r.optJSONObject("heater") != null

    private fun roomTemp(r: JSONObject): Double? {
        val sensor = num(r.optJSONObject("sensor_state")?.optJSONObject("values"), "temperature")
        return if (sensor != null && (r.optString("regulation") != "ac" || ac(r) == null)) sensor else num(ac(r)?.optJSONObject("state"), "indoor")
    }

    private fun roomOn(r: JSONObject): Boolean =
        ac(r)?.optJSONObject("state")?.optBoolean("power") ?: (r.optJSONObject("heater")?.optBoolean("enabled") ?: false)

    private fun target(r: JSONObject): Double? = num(r, "target") ?: num(ac(r)?.optJSONObject("state"), "target")

    private fun roomState(r: JSONObject): String {
        if (!controllable(r)) return ""
        if (ac(r)?.optBoolean("online", true) == false) return "Klimatizace je offline"
        if (!roomOn(r)) return "Vypnuto"
        val mode = if (ac(r) == null) "Topení" else MODES[ac(r)?.optJSONObject("state")?.optString("mode")] ?: "Zapnuto"
        return mode + (target(r)?.let { ", nastaveno ${degrees(it)}" } ?: "")
    }

    private fun lightState(l: JSONObject) = when {
        !l.optBoolean("online") -> "Nedostupné"
        l.optBoolean("on") -> "Svítí"
        else -> "Zhasnuto"
    }

    private fun vacuumState(v: JSONObject): String = when {
        !v.optBoolean("address") -> "Chybí adresa"
        v.isNull("online") -> "Zjišťuji stav"
        !v.optBoolean("online") -> "Nedostupný"
        else -> v.optString("text") + if (v.isNull("battery")) "" else ", baterie ${v.optInt("battery")} %"
    }
}
