package org.optigate.app.core

/**
 * Where the phone finds the box: the endpoint its tunnel uses now, those
 * the box offers (the home connection's first, then the box's own address
 * on the home Wi-Fi) and the one used before the box offered others, in
 * case the new one is wrong.
 */
data class TunnelEndpoints(
    val current: String,
    val offered: List<String>,
    val before: String? = null,
) {

    init {
        require(offered.isNotEmpty()) { "no endpoint" }
        require((offered + current + listOfNotNull(before)).all(::valid)) { "bad endpoint" }
    }

    fun preferred(): String = offered.first()

    fun atPreferred(): Boolean = current == preferred()

    /** In the order a search tries them, the current one included: a name may have a new address by now. */
    fun candidates(): List<String> = (offered + listOfNotNull(before)).distinct()

    fun using(endpoint: String): TunnelEndpoints = copy(current = endpoint)

    /** What a check-in's answer offers; an older box offers none. Only a new first one moves the phone. */
    fun offeredNow(latest: List<String>): TunnelEndpoints =
        when {
            latest.isEmpty() || latest == offered -> this
            latest.first() == preferred() -> copy(offered = latest)
            else -> TunnelEndpoints(latest.first(), latest, current.takeUnless { it in latest })
        }

    companion object {
        private val HOST_AND_PORT = Regex("[A-Za-z0-9.-]+:[0-9]{1,5}")

        /** It becomes a line of the tunnel's configuration. */
        fun valid(endpoint: String): Boolean = HOST_AND_PORT.matches(endpoint)
    }
}
