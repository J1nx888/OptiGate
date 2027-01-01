package org.optigate.app.core

import org.json.JSONArray
import org.json.JSONObject

/**
 * The tunnel the box hands out at enrolment, without the phone's private
 * key, which is kept apart (device/TunnelKeyVault.kt).
 */
class TunnelSettings(
    private val address: String,
    /** The box's address in the tunnel, where it also answers the app's requests (internal #819). */
    val resolver: String,
    private val boxPublicKey: String,
    val endpoints: TunnelEndpoints,
    private val mtu: Int,
    private val keepaliveSeconds: Int,
) {

    init {
        require(address.isNotEmpty() && resolver.isNotEmpty()) { "no address" }
        require(boxPublicKey.isNotEmpty()) { "no peer" }
        require(mtu in MIN_MTU..MAX_MTU) { "MTU out of range" }
        require(keepaliveSeconds > 0) { "no keepalive" }
    }

    fun withEndpoints(latest: TunnelEndpoints): TunnelSettings =
        TunnelSettings(address, resolver, boxPublicKey, latest, mtu, keepaliveSeconds)

    /** The wg-quick text the tunnel library parses, as the box's PhoneConfig writes it but for the `outside` apps. */
    fun configText(
        privateKey: String,
        scope: TunnelScope = TunnelScope.Everything,
        outside: Set<String> = emptySet(),
    ): String =
        listOfNotNull(
            "[Interface]",
            "PrivateKey = $privateKey",
            "Address = $address/32",
            "DNS = ${scope.dns(resolver)}",
            "MTU = $mtu",
            excluded(outside),
            "",
            "[Peer]",
            "PublicKey = $boxPublicKey",
            "Endpoint = ${endpoints.current}",
            "AllowedIPs = ${scope.allowedIps(resolver)}",
            "PersistentKeepalive = $keepaliveSeconds",
            "",
        ).joinToString(separator = "\n")

    private fun excluded(outside: Set<String>): String? =
        if (outside.isEmpty()) null else "ExcludedApplications = ${outside.joinToString()}"

    fun toJson(): JSONObject =
        JSONObject()
            .put("address", address)
            .put("resolver", resolver)
            .put("box_public_key", boxPublicKey)
            .put(ENDPOINT, endpoints.current)
            .put(OFFERED, JSONArray(endpoints.offered))
            .putOpt(BEFORE, endpoints.before)
            .put("mtu", mtu)
            .put("keepalive_seconds", keepaliveSeconds)

    companion object {
        // IPv4's minimum datagram size up to Ethernet's frame.
        private const val MIN_MTU = 576
        private const val MAX_MTU = 1500

        private const val ENDPOINT = "endpoint"
        private const val OFFERED = "offered_endpoints"
        private const val BEFORE = "endpoint_before"

        /** The enrolment answer, or what toJson() stored. */
        fun from(json: JSONObject): TunnelSettings =
            TunnelSettings(
                address = json.getString("address"),
                resolver = json.getString("resolver"),
                boxPublicKey = json.getString("box_public_key"),
                endpoints = endpoints(json),
                mtu = json.getInt("mtu"),
                keepaliveSeconds = json.getInt("keepalive_seconds"),
            )

        /** The enrolment answer, and what an older app stored, name only the one. */
        private fun endpoints(json: JSONObject): TunnelEndpoints {
            val current = json.getString(ENDPOINT)
            val offered = json.optJSONArray(OFFERED)
                ?.let { array -> (0 until array.length()).map { array.getString(it) } }
                ?: listOf(current)

            return TunnelEndpoints(current, offered, if (json.isNull(BEFORE)) null else json.getString(BEFORE))
        }
    }
}
