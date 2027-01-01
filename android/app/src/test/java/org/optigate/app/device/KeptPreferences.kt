package org.optigate.app.device

import android.content.SharedPreferences

/** An app's preferences file, with what is only in memory apart from what is on disk, as when Android ends the app. */
class KeptPreferences(private val disk: MutableMap<String, Any> = mutableMapOf()) : SharedPreferences {

    private val memory = disk.toMutableMap()

    /** What the app started again finds, when Android ended it before `apply` had written anything. */
    fun afterAKill() = KeptPreferences(disk.toMutableMap())

    override fun getAll(): Map<String, *> = memory.toMap()

    override fun getString(key: String, default: String?): String? = memory[key] as String? ?: default

    override fun getInt(key: String, default: Int): Int = memory[key] as Int? ?: default

    override fun getLong(key: String, default: Long): Long = memory[key] as Long? ?: default

    override fun getFloat(key: String, default: Float): Float = throw UnsupportedOperationException()

    override fun getBoolean(key: String, default: Boolean): Boolean = throw UnsupportedOperationException()

    override fun getStringSet(key: String, default: Set<String>?): Set<String>? = throw UnsupportedOperationException()

    override fun contains(key: String): Boolean = key in memory

    override fun edit(): SharedPreferences.Editor = Changes()

    override fun registerOnSharedPreferenceChangeListener(listener: SharedPreferences.OnSharedPreferenceChangeListener) = Unit

    override fun unregisterOnSharedPreferenceChangeListener(listener: SharedPreferences.OnSharedPreferenceChangeListener) = Unit

    private inner class Changes : SharedPreferences.Editor {

        private val removed = mutableSetOf<String>()

        private val put = mutableMapOf<String, Any>()

        override fun putString(key: String, value: String?) = keep(key, value)

        override fun putInt(key: String, value: Int) = keep(key, value)

        override fun putLong(key: String, value: Long) = keep(key, value)

        override fun putFloat(key: String, value: Float) = keep(key, value)

        override fun putBoolean(key: String, value: Boolean) = keep(key, value)

        override fun putStringSet(key: String, values: Set<String>?) = keep(key, values)

        override fun remove(key: String) = keep(key, null)

        override fun clear(): SharedPreferences.Editor {
            removed.addAll(memory.keys)

            return this
        }

        override fun apply() {
            memory.keys.removeAll(removed)
            memory.putAll(put)
        }

        override fun commit(): Boolean {
            apply()
            disk.clear()
            disk.putAll(memory)
            return true
        }

        private fun keep(key: String, value: Any?): SharedPreferences.Editor {
            put.remove(key)

            if (value == null) {
                removed.add(key)
            } else {
                put[key] = value
            }

            return this
        }
    }
}
