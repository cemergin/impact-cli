package example.billing

import jakarta.persistence.Entity
import jakarta.persistence.ManyToOne
import jakarta.persistence.OneToMany

interface Payable
open class Record
enum class Currency { USD, EUR }
data class Money(val currency: Currency, val cents: Long)

@Entity
class Customer : Record()

@Entity
class Invoice(
    @ManyToOne val customer: Customer,
    val total: Money,
) : Record(), Payable

@Entity
class Subscription(
    @ManyToOne val owner: Customer,
    val monthlyPrice: Money,
) : Record(), Payable

@Entity
class Statement(
    @OneToMany val invoices: List<Invoice>,
    val recipient: Customer,
) : Record()

class Checkout {
    fun submit(item: Payable) = Unit
    fun bill(invoice: Invoice) = submit(invoice)
}
