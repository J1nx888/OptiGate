package org.optigate.app.spike

import android.app.role.RoleManager
import org.json.JSONObject

/**
 * Whether Android's own content-safety API (SDK 37.2) is on this phone,
 * and whether its role exists and is held (design note 12.2 #11). The app
 * compiles against SDK 35, so both are looked up by name.
 */
class ContentSafetyProbe(private val roles: RoleManager) {

    fun describe(): JSONObject {
        val role = roleName()

        return JSONObject()
            .put("managerClass", classPresent())
            .put("role", role ?: "absent")
            .put("roleAvailable", role != null && roles.isRoleAvailable(role))
            .put("roleHeld", role != null && roles.isRoleHeld(role))
    }

    private fun classPresent(): Boolean =
        try {
            Class.forName(MANAGER_CLASS)
            true
        } catch (absent: ClassNotFoundException) {
            false
        }

    private fun roleName(): String? =
        try {
            RoleManager::class.java.getField(ROLE_FIELD).get(null) as String
        } catch (absent: NoSuchFieldException) {
            null
        }

    private companion object {
        const val MANAGER_CLASS = "android.app.contentsafety.ContentSafetyManager"
        const val ROLE_FIELD = "ROLE_CONTENT_SAFETY"
    }
}
